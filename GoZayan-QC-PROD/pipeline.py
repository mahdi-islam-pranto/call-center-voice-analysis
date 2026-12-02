"""
GoZayaan QC evaluation of one call.

  Pass 1 (audio)                                   -> ListeningNotes: transcript, events, claims, voice
  Pass 2 (audio + notes + policies + rulings + refs) -> ScoringOutput: rating + evidence + reason per criterion
  Code                                             -> quote verification, consistency checks, total score

The model never adds up the score and never has the final word on a doubtful call:
anything the code cannot verify sets needs_review with a reason.
"""
import base64
import logging
import os
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

import config
from audio import AudioSource
import kb
from prompts import build_kb_message, build_listening_prompt, build_scoring_prompt, prompt_version
from schemas import CriterionResult, KBSectionRef, ListeningNotes, QCResult, ScoringOutput, VerifiedKBQuote, VerifiedQuote

logger = logging.getLogger("gozayaan_qc")


@dataclass
class CallMeta:
    recording_id: Optional[str] = None
    agent_name: Optional[str] = None
    agent_id: Optional[str] = None
    call_date: Optional[str] = None


@dataclass
class EvaluationOutcome:
    result: QCResult
    usage: dict
    prompt_version: str
    models: dict[str, str]


# ---------------------------------------------------------------------------
# LLM plumbing
# ---------------------------------------------------------------------------


def _build_llm(model: str, thinking_level: str = "") -> ChatGoogleGenerativeAI:
    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is not set.")
    kwargs: dict[str, Any] = {"model": model, "google_api_key": api_key}
    if thinking_level:
        kwargs["thinking_level"] = thinking_level
    if config.TEMPERATURE:
        kwargs["temperature"] = float(config.TEMPERATURE)
    return ChatGoogleGenerativeAI(**kwargs)


_TOKEN_KEYS = ("input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")


def _add_usage(bucket: dict, raw_message) -> None:
    """Adds one Gemini request (including schema retries) to a pass's usage. output_tokens includes reasoning."""
    meta = getattr(raw_message, "usage_metadata", None) or {}
    bucket["requests"] = bucket.get("requests", 0) + 1
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        bucket[key] = bucket.get(key, 0) + int(meta.get(key) or 0)
    reasoning = int((meta.get("output_token_details") or {}).get("reasoning") or 0)
    bucket["reasoning_tokens"] = bucket.get("reasoning_tokens", 0) + reasoning


def _pass_usage(usage: dict, name: str, model: str) -> dict:
    return usage.setdefault(name, {"model": model, "requests": 0, **{k: 0 for k in _TOKEN_KEYS}})


def summarize_usage(passes: dict, audio_seconds: Optional[float]) -> dict:
    """
    Per-pass token counts -> what is saved with the evaluation: totals, per pass, and cost in USD
    (null when the prices are not set in .env). Every request sends the whole recording, so audio
    tokens = AUDIO_TOKENS_PER_SECOND x duration x requests (an estimate; Gemini reports one input total).
    """
    summary: dict[str, Any] = {k: 0 for k in _TOKEN_KEYS}
    summary.update(audio_input_tokens=0, requests=0, cost_usd=None, passes={})
    costs = []
    for name, b in passes.items():
        b = dict(b)
        per_request = round(config.AUDIO_TOKENS_PER_SECOND * audio_seconds) if audio_seconds else 0
        b["audio_input_tokens"] = min(b["input_tokens"], per_request * b["requests"])
        price = config.PRICES.get(name) or {}
        b["cost_usd"] = None
        if price.get("input") is not None and price.get("output") is not None:
            audio_price = price["audio_input"] if price.get("audio_input") is not None else price["input"]
            b["cost_usd"] = round(((b["input_tokens"] - b["audio_input_tokens"]) * price["input"]
                                   + b["audio_input_tokens"] * audio_price
                                   + b["output_tokens"] * price["output"]) / 1_000_000, 6)
        costs.append(b["cost_usd"])
        for key in (*_TOKEN_KEYS, "audio_input_tokens", "requests"):
            summary[key] += b[key]
        summary["passes"][name] = b
    if costs and all(c is not None for c in costs):
        summary["cost_usd"] = round(sum(costs), 6)
    return summary


async def _invoke_structured(llm: ChatGoogleGenerativeAI, schema, messages: list, label: str, usage: dict):
    """Structured call, retried when the reply does not match the schema (429 / 503 are retried by the client)."""
    structured = llm.with_structured_output(schema, include_raw=True)
    error = None
    for _ in range(config.LLM_RETRIES + 1):
        result = await structured.ainvoke(messages)
        _add_usage(usage, result["raw"])
        if result["parsed"] is not None:
            return result["parsed"]
        error = result.get("parsing_error")
        logger.warning("[%s] reply did not match the schema, retrying: %r", label, error)
    raise ValueError(f"{label}: Gemini did not return a valid response ({error!r}).")


def _audio_part(audio: AudioSource) -> dict:
    return {"type": "media", "mime_type": audio.mime_type, "data": base64.standard_b64encode(audio.data).decode()}


def _mmss(seconds: Optional[float]) -> str:
    if seconds is None:
        return "unknown"
    s = int(round(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def _parse_ts(ts: str) -> Optional[int]:
    parts = re.findall(r"\d+", ts or "")
    if not parts or len(parts) > 3:
        return None
    total = 0
    for p in parts:
        total = total * 60 + int(p)
    return total


def short_error(e: Exception) -> str:
    text = str(e)
    message = re.search(r"'message': '(.*?)'", text)
    return message.group(1).strip() if message else text[:300]


# ---------------------------------------------------------------------------
# Passes
# ---------------------------------------------------------------------------


async def run_listening(audio: AudioSource, system_prompt: str, usage: dict) -> ListeningNotes:
    llm = _build_llm(config.LISTENING_MODEL, config.LISTENING_THINKING)
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=[
            _audio_part(audio),
            {"type": "text", "text": f"Recording length: {_mmss(audio.duration_seconds)}. Produce the complete listening notes."},
        ]),
    ]
    return await _invoke_structured(llm, ListeningNotes, messages, f"{audio.file_name} / listening",
                                    _pass_usage(usage, "listening", config.LISTENING_MODEL))


async def run_scoring(audio: AudioSource, notes: ListeningNotes, system_prompt: str, kb_message: str,
                      usage: dict) -> ScoringOutput:
    llm = _build_llm(config.SCORING_MODEL, config.SCORING_THINKING)
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=[
            _audio_part(audio),
            {"type": "text", "text": (
                f"Recording length: {_mmss(audio.duration_seconds)}.\n\n{kb_message}"
                f"LISTENING NOTES:\n{notes.model_dump_json()}\n\nScore this call."
            )},
        ]),
    ]
    return await _invoke_structured(llm, ScoringOutput, messages, f"{audio.file_name} / scoring",
                                    _pass_usage(usage, "scoring", config.SCORING_MODEL))


# ---------------------------------------------------------------------------
# Evidence verification
# ---------------------------------------------------------------------------

_SEPARATORS = re.compile(r"[\s.,!?।৷;:\"'“”‘’\-–—()\[\]…]+")


def _norm(text: str) -> str:
    return _SEPARATORS.sub(" ", (text or "").lower()).strip()


def _quote_found(quote: str, turns: list[str]) -> bool:
    """Normalised substring match, else >= 80% of the quote matched in blocks of 4+ characters within one turn."""
    q = _norm(quote)
    if len(q) < 3:
        return False
    if q in " ".join(turns):
        return True
    best = 0
    for text in turns:
        blocks = SequenceMatcher(None, q, text, autojunk=False).get_matching_blocks()
        best = max(best, sum(b.size for b in blocks if b.size >= 4))
    return best / len(q) >= 0.8


# ---------------------------------------------------------------------------
# Result assembly
# ---------------------------------------------------------------------------


def _consistency_checks(notes: ListeningNotes, ratings: dict[str, str]) -> list[str]:
    """Contradictions between what was observed and how it was scored - what a human QA would query."""
    reasons = []
    events = {}
    for e in notes.events:
        events.setdefault(e.type, []).append(e)

    def at(kind: str) -> str:
        return ", ".join(e.t for e in events.get(kind, [])[:3])

    if ratings.get("active_listening") == "Good" and events.get("agent_asks_for_info_already_given"):
        reasons.append(f"Active Listening is Good, but the agent asked for information already given at {at('agent_asks_for_info_already_given')}.")
    if ratings.get("no_assistance") == "Good" and (events.get("colleague_consultation") or events.get("transfer_for_help")):
        reasons.append(f"No Assistance is Good, but a colleague consultation / transfer was heard at {at('colleague_consultation') or at('transfer_for_help')}.")
    long_holds = [e for e in events.get("hold", []) if (e.duration_seconds or 0) >= 90]
    if ratings.get("no_assistance") == "Good" and long_holds:
        reasons.append(f"No Assistance is Good despite a hold of {long_holds[0].duration_seconds}s at {long_holds[0].t}.")
    if ratings.get("product_knowledge") == "Good" and any(not c.checked_first for c in notes.agent_claims):
        claim = next(c for c in notes.agent_claims if not c.checked_first)
        reasons.append(f"Product/Service Knowledge is Good, but at {claim.t} the agent stated without checking: {claim.claim}")
    wrong = [p for p in notes.voice.pronunciation_check if p.mispronounced]
    if ratings.get("language_proficiency") == "Good" and (wrong or notes.voice.energy == "lethargic"):
        found = ", ".join(f"{p.word} said as '{p.said_as}'" for p in wrong[:3]) or "lethargic voice"
        reasons.append(f"Language Proficiency is Good, but the listening pass noted: {found}.")
    if ratings.get("first_contact_resolution") == "Good" and notes.resolution_status in ("unresolved", "partially_resolved"):
        reasons.append(f"First Contact Resolution is Good, but the outcome was noted as {notes.resolution_status}.")
    if events.get("customer_asks_for_supervisor") and ratings.get("escalation") == "Good" and not events.get("escalation_to_team"):
        reasons.append(f"The customer asked for a supervisor at {at('customer_asks_for_supervisor')}, but Escalation is Good.")
    return reasons


def _apply_qa_satisfaction_rule(results: list[CriterionResult]) -> None:
    """Sets QA Satisfaction from the other criteria (rubric.yaml: qa_satisfaction_rule)."""
    rule = config.QA_SATISFACTION_RULE
    if not rule:
        return
    target = next((r for r in results if r.key == rule["criterion"]), None)
    others = [r for r in results if r.key != rule["criterion"]]
    if target is None or not others:
        return
    total, best = sum(r.score for r in others), max(config.SCORES.values())
    if all(r.score == best for r in others):
        rating = "Good"
    elif total >= float(rule.get("average_if_others_at_least", 0)):
        rating = "Average"
    else:
        rating = "Bad"
    explanation = f"Other {len(others)} criteria total {total:g}/{len(others) * best:g}, which gives {rating} under the QA Satisfaction rule."
    target.reason = f"{explanation} {target.reason}"
    target.rating, target.score = rating, config.SCORES[rating]
    if rating == "Good":
        target.improvement = None


_KB_MARKUP = re.compile(r"[\\|*#`]")


def _kb_quote_found(quote: str, section_text: str) -> bool:
    """Same matching as transcript quotes, against the section's lines (markdown escapes and table pipes ignored)."""
    lines = [_norm(_KB_MARKUP.sub(" ", line)) for line in section_text.splitlines() if line.strip()]
    # The whole section is also a candidate, so a quote spanning several lines (a numbered list) can match.
    return _quote_found(_KB_MARKUP.sub(" ", quote), lines + [" ".join(lines)])


def build_result(meta: CallMeta, audio: AudioSource, notes: ListeningNotes, scoring: ScoringOutput,
                 kb_sections: Optional[list[kb.Section]] = None) -> QCResult:
    """kb_sections: the knowledge base sections sent with the call ('sections' mode); None in 'full' mode."""
    review: list[str] = []
    all_kb = {s.id.lower(): s for s in kb.load()[0]}
    sent_kb = {s.id.lower() for s in kb_sections} if kb_sections is not None else set(all_kb)
    turns = [_norm(t.text) for t in notes.transcript]
    by_key = {c.criterion_key.strip().lower(): c for c in scoring.criteria}

    results: list[CriterionResult] = []
    for i, criterion in enumerate(config.CRITERIA):
        ev = by_key.get(criterion.key)
        if ev is None and len(scoring.criteria) == len(config.CRITERIA):
            ev = scoring.criteria[i]  # key mangled but order kept
        if ev is None:
            review.append(f"{criterion.name}: not scored by the AI - score manually.")
            results.append(CriterionResult(
                key=criterion.key, name=criterion.name, score=config.SCORES["Bad"], rating="Bad",
                reason="Not scored by the AI.", evidence=[], confidence="low",
            ))
            continue

        evidence = []
        for q in ev.evidence:
            ts = _parse_ts(q.t)
            in_range = ts is None or audio.duration_seconds is None or ts <= audio.duration_seconds + 5
            evidence.append(VerifiedQuote(**q.model_dump(), verified=in_range and _quote_found(q.quote, turns)))
        unverified = [q for q in evidence if not q.verified]
        if unverified and len(unverified) == len(evidence) and ev.rating != "Good":
            review.append(f"{criterion.name}: rated {ev.rating}, but none of its quotes were found in the transcript.")
        if ev.rating == "Good" and ev.faults:
            review.append(f"{criterion.name}: rated Good although the AI listed fault(s): {'; '.join(ev.faults[:2])}")
        if ev.confidence == "low":
            review.append(f"{criterion.name}: AI confidence is low.")
        kb_evidence = []
        for q in ev.kb_evidence:
            sid = q.section_id.strip().strip("[]").rstrip(".").lower()
            section = all_kb.get(sid) if sid in sent_kb else None
            kb_evidence.append(VerifiedKBQuote(
                section_id=section.id if section else q.section_id, quote=q.quote,
                section_title=section.title if section else None,
                verified=section is not None and _kb_quote_found(q.quote, section.text),
            ))
        bad_kb = [q for q in kb_evidence if not q.verified]
        if bad_kb:
            review.append(f"{criterion.name}: knowledge base quote not found in section {bad_kb[0].section_id} "
                          f"('{bad_kb[0].quote[:80]}') - check the rule the AI relied on.")

        results.append(CriterionResult(
            key=criterion.key, name=criterion.name, score=config.SCORES[ev.rating], rating=ev.rating,
            reason=ev.reason, faults=ev.faults, evidence=evidence, kb_evidence=kb_evidence,
            improvement=ev.improvement if ev.rating != "Good" else None, confidence=ev.confidence,
        ))

    _apply_qa_satisfaction_rule(results)
    review += _consistency_checks(notes, {r.key: r.rating for r in results})
    if notes.audio_quality == "poor":
        review.append("Poor audio quality.")
    if not notes.recording_complete:
        review.append("Recording appears incomplete (starts mid-call or is cut off).")
    if scoring.reviewer_note:
        review.append(f"AI note: {scoring.reviewer_note}")

    call_type = scoring.call_type if scoring.call_type in config.CALL_TYPES else "Other"
    if kb_sections is None:  # full mode: list the sections the scores actually cited
        cited = dict.fromkeys(q.section_id.lower() for c in results for q in c.kb_evidence if q.verified)
        kb_used = [all_kb[r] for r in cited]
    else:
        kb_used = kb_sections

    return QCResult(
        recording_id=meta.recording_id,
        agent_name=meta.agent_name or notes.agent_name,
        agent_id=meta.agent_id,
        call_date=meta.call_date,
        criteria=results,
        total_score=sum(r.score for r in results),
        max_score=config.MAX_SCORE,
        booking_reference=notes.booking_reference,
        call_type=call_type,
        areas_of_improvement=scoring.areas_of_improvement,
        call_summary=scoring.call_summary,
        call_direction=notes.call_direction,
        duration_seconds=audio.duration_seconds,
        needs_review=bool(review),
        review_reasons=review,
        knowledge_base_sections=[KBSectionRef(id=s.id, title=s.title) for s in kb_used],
        transcript=notes.transcript,
        events=notes.events,
        voice=notes.voice,
    )


async def evaluate_call(audio: AudioSource, meta: CallMeta, usage: Optional[dict] = None) -> EvaluationOutcome:
    """usage: per-pass token counts are added to this dict, so the caller still has them if the call fails."""
    listening_prompt = build_listening_prompt()
    scoring_prompt = build_scoring_prompt()  # built once per call so the version matches what was sent
    usage = {} if usage is None else usage
    notes = await run_listening(audio, listening_prompt, usage)
    kb_message, kb_sections, unknown = build_kb_message(notes.kb_sections)
    if unknown:
        logger.info("[%s] ignored unknown knowledge base ids: %s", audio.file_name, unknown)
    scoring = await run_scoring(audio, notes, scoring_prompt, kb_message, usage)
    return EvaluationOutcome(
        result=build_result(meta, audio, notes, scoring, kb_sections if kb_message else None),
        usage=summarize_usage(usage, audio.duration_seconds),
        prompt_version=prompt_version(listening_prompt, scoring_prompt),
        models={"listening": config.LISTENING_MODEL, "scoring": config.SCORING_MODEL},
    )
