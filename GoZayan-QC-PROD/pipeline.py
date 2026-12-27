"""
GoZayaan QC evaluation of one call.

  Pass 1 (audio)                                   -> ListeningNotes: transcript, events, claims, voice
  Pass 2 (audio + notes + policies + rulings + refs) -> ScoringOutput: rating + evidence + reason per criterion
         (QC_SCORING_AUDIO=false: notes + ... only, no audio)
  Each pass runs on Gemini, OpenRouter or OpenAI (config.ModelSpec; QC_LISTENING_PROVIDER / QC_SCORING_PROVIDER).
  Code                                             -> quote verification, fact rules, consistency checks, total score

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

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

import config
from audio import AudioSource
import kb
from prompts import build_kb_message, build_listening_prompt, build_scoring_prompt, kb_in_system_prompt, prompt_version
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


_API_KEYS = {"gemini": "GOOGLE_API_KEY", "openai": "OPENAI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def _build_llm(spec: config.ModelSpec) -> BaseChatModel:
    key_name = _API_KEYS.get(spec.provider)
    if key_name is None:
        raise ValueError(f"Unknown model provider '{spec.provider}'.")
    api_key = os.environ.get(key_name)
    if not api_key:
        raise ValueError(f"{key_name} is not set (needed for {spec.label()}).")
    kwargs: dict[str, Any] = {"model": spec.model}
    if config.TEMPERATURE:
        kwargs["temperature"] = float(config.TEMPERATURE)
    if spec.provider == "gemini":
        if spec.thinking:
            kwargs["thinking_level"] = spec.thinking
        return ChatGoogleGenerativeAI(google_api_key=api_key, timeout=config.LLM_TIMEOUT, **kwargs)

    from langchain_openai import ChatOpenAI  # OpenAI and OpenRouter (OpenAI-compatible API)
    kwargs.update(api_key=api_key, use_responses_api=False, max_retries=3, timeout=config.LLM_TIMEOUT)
    if spec.provider == "openai":
        if spec.thinking:
            kwargs["reasoning_effort"] = spec.thinking
        if config.MAX_OUTPUT_TOKENS:
            kwargs["max_tokens"] = config.MAX_OUTPUT_TOKENS
    else:
        # require_parameters: only route to hosts of the model that support structured output.
        extra: dict[str, Any] = {"provider": {"require_parameters": True}}
        if spec.thinking:
            extra["reasoning"] = {"effort": spec.thinking}
        if config.MAX_OUTPUT_TOKENS:
            extra["max_tokens"] = config.MAX_OUTPUT_TOKENS  # OpenRouter's name for it (not max_completion_tokens)
        kwargs.update(base_url=config.OPENROUTER_BASE_URL, extra_body=extra)
    return ChatOpenAI(**kwargs)


_TOKEN_KEYS = ("input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")


def _add_usage(bucket: dict, raw_message) -> None:
    """Adds one request (including schema retries) to a pass's usage. output_tokens includes reasoning.
    Keys starting with _ are working values for summarize_usage and are not saved."""
    meta = getattr(raw_message, "usage_metadata", None) or {}
    bucket["requests"] = bucket.get("requests", 0) + 1
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        bucket[key] = bucket.get(key, 0) + int(meta.get(key) or 0)
    reasoning = int((meta.get("output_token_details") or {}).get("reasoning") or 0)
    bucket["reasoning_tokens"] = bucket.get("reasoning_tokens", 0) + reasoning
    # OpenAI / OpenRouter report audio tokens, and OpenRouter the cost it billed.
    audio = int((meta.get("input_token_details") or {}).get("audio") or 0)
    bucket["_reported_audio_tokens"] = bucket.get("_reported_audio_tokens", 0) + audio
    cost = ((getattr(raw_message, "response_metadata", None) or {}).get("token_usage") or {}).get("cost")
    if isinstance(cost, (int, float)):
        bucket["_reported_cost"] = bucket.get("_reported_cost", 0.0) + float(cost)


def _pass_usage(usage: dict, name: str, spec: config.ModelSpec) -> dict:
    return usage.setdefault(name, {"model": spec.model, "requests": 0, **{k: 0 for k in _TOKEN_KEYS},
                                   "_audio_sent": spec.audio})


def summarize_usage(passes: dict, audio_seconds: Optional[float]) -> dict:
    """
    Per-pass token counts -> what is saved with the evaluation: totals, per pass, and cost in USD
    (null when the prices are not set in .env and the provider did not report a cost). Every request of an
    audio pass sends the whole recording, so audio tokens = the count the provider reported, else
    AUDIO_TOKENS_PER_SECOND x duration x requests (an estimate; Gemini reports one input total).
    """
    summary: dict[str, Any] = {k: 0 for k in _TOKEN_KEYS}
    summary.update(audio_input_tokens=0, requests=0, cost_usd=None, passes={})
    costs = []
    for name, b in passes.items():
        b = dict(b)
        audio_sent, reported_audio = b.pop("_audio_sent", True), b.pop("_reported_audio_tokens", 0)
        reported_cost = b.pop("_reported_cost", None)
        per_request = round(config.AUDIO_TOKENS_PER_SECOND * audio_seconds) if audio_seconds else 0
        estimate = reported_audio or per_request * b["requests"]
        b["audio_input_tokens"] = min(b["input_tokens"], estimate) if audio_sent else 0
        price = config.PRICES.get(name) or {}
        b["cost_usd"] = round(reported_cost, 6) if reported_cost is not None else None  # what OpenRouter billed
        if b["cost_usd"] is None and price.get("input") is not None and price.get("output") is not None:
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


def _reply_errors() -> tuple:
    """Exceptions that mean 'the reply was cut off / not valid JSON for the schema' - worth a retry."""
    errors: tuple = (ValueError,)  # includes pydantic ValidationError and JSONDecodeError
    try:
        from openai import ContentFilterFinishReasonError, LengthFinishReasonError
        errors += (LengthFinishReasonError, ContentFilterFinishReasonError)
    except ImportError:
        pass
    return errors


def _openai_response_format(schema) -> dict:
    """The schema as an OpenAI strict JSON schema (also used for OpenRouter). Sent as a plain schema, so the
    reply comes back as JSON and is validated here: a reply wrapped in a list is unwrapped, and failed
    attempts still have their tokens counted."""
    from openai.lib._pydantic import to_strict_json_schema
    return {"name": schema.__name__, "schema": to_strict_json_schema(schema), "strict": True}


async def _invoke_structured(llm: BaseChatModel, spec: config.ModelSpec, schema, messages: list, label: str,
                             usage: dict):
    """Structured call, retried when the reply does not match the schema (429 / 503 are retried by the client)."""
    gemini = spec.provider == "gemini"
    if gemini:
        structured = llm.with_structured_output(schema, include_raw=True)
    else:
        structured = llm.with_structured_output(_openai_response_format(schema), method="json_schema", include_raw=True)
    error = None
    for _ in range(config.LLM_RETRIES + 1):
        try:
            result = await structured.ainvoke(messages)
        except _reply_errors() as e:
            error = e
            logger.warning("[%s] reply could not be read, retrying: %r", label, e)
            continue
        _add_usage(usage, result["raw"])
        parsed = result["parsed"]
        if not gemini and parsed is not None:
            if isinstance(parsed, list) and len(parsed) == 1:
                parsed = parsed[0]
            try:
                parsed = schema.model_validate(parsed)
            except ValueError as e:
                parsed, result["parsing_error"] = None, e
        if parsed is not None:
            return parsed
        error = result.get("parsing_error")
        logger.warning("[%s] reply did not match the schema, retrying: %r", label, error)
    raise ValueError(f"{label}: {spec.label()} did not return a valid response ({error!r}).")


# input_audio formats of the OpenAI-compatible API
_AUDIO_FORMATS = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav", "audio/x-wav": "wav",
                  "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/ogg": "ogg"}


def _audio_part(audio: AudioSource, provider: str = "gemini") -> dict:
    data = base64.standard_b64encode(audio.data).decode()
    if provider == "gemini":
        return {"type": "media", "mime_type": audio.mime_type, "data": data}
    fmt = _AUDIO_FORMATS.get(audio.mime_type, audio.mime_type.split("/")[-1])
    return {"type": "input_audio", "input_audio": {"data": data, "format": fmt}}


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
    text = message.group(1).strip() if message else text[:300].strip()
    return text or type(e).__name__  # e.g. a timeout carries no message


# ---------------------------------------------------------------------------
# Passes
# ---------------------------------------------------------------------------


async def run_listening(audio: AudioSource, system_prompt: str, usage: dict,
                        spec: Optional[config.ModelSpec] = None) -> ListeningNotes:
    spec = spec or config.LISTENING
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=[
            _audio_part(audio, spec.provider),
            {"type": "text", "text": f"Recording length: {_mmss(audio.duration_seconds)}. Produce the complete listening notes."},
        ]),
    ]
    return await _invoke_structured(_build_llm(spec), spec, ListeningNotes, messages, f"{audio.file_name} / listening",
                                    _pass_usage(usage, "listening", spec))


async def run_scoring(audio: AudioSource, notes: ListeningNotes, system_prompt: str, kb_message: str,
                      usage: dict, spec: Optional[config.ModelSpec] = None) -> ScoringOutput:
    """spec.audio = False: the recording is not sent (the system prompt must be build_scoring_prompt(audio=False))."""
    spec = spec or config.SCORING
    text = {"type": "text", "text": (
        f"Recording length: {_mmss(audio.duration_seconds)}.\n\n{kb_message}"
        f"LISTENING NOTES:\n{notes.model_dump_json()}\n\nScore this call."
    )}
    content = [_audio_part(audio, spec.provider), text] if spec.audio else [text]
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=content)]
    return await _invoke_structured(_build_llm(spec), spec, ScoringOutput, messages, f"{audio.file_name} / scoring",
                                    _pass_usage(usage, "scoring", spec))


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


def _mispronounced_words(notes: ListeningNotes) -> list[str]:
    """Words the listening pass flagged, or whose said_as matches a watch-list 'wrong' pattern (rubric.yaml)."""
    found: dict[str, str] = {}
    for p in notes.voice.pronunciation_check:
        said = (p.said_as or "").strip().lower()
        watch = next((w for w in config.PRONUNCIATION_WATCH_LIST
                      if _norm(w["word"]) and _norm(w["word"]) in _norm(p.word)), None)
        matches_wrong = bool(watch and any(rx.search(said) for rx in watch["wrong"]))
        if p.mispronounced or matches_wrong:
            found.setdefault(_norm(p.word), f"'{p.word}' said as '{p.said_as}' at {p.t}")
    return list(found.values())


def _lower(result: CriterionResult, rating: str, why: str) -> bool:
    """Lowers a criterion to `rating` if it is rated higher. Returns True if it changed."""
    if config.SCORES[rating] >= result.score:
        return False
    result.reason = f"{result.reason} [Lowered from {result.rating} to {rating}: {why}]"
    result.rating, result.score = rating, config.SCORES[rating]
    return True


def apply_fact_rules(notes: ListeningNotes, results: list[CriterionResult]) -> None:
    """rubric.yaml fact_rules: ratings the facts the AI itself recorded do not allow."""
    rules = config.FACT_RULES
    by_key = {r.key: r for r in results}
    if rules.get("good_requires_no_faults"):
        for r in results:
            if r.rating == "Good" and r.faults and r.key != config.QA_SATISFACTION_RULE.get("criterion"):
                _lower(r, "Average", "the AI listed a fault for it - " + "; ".join(r.faults[:2]))
                r.improvement = r.improvement or r.faults[0]
    lang_rule, lang = rules.get("language_proficiency") or {}, by_key.get("language_proficiency")
    if lang is not None and lang_rule.get("enabled"):
        words = _mispronounced_words(notes)
        energy = notes.voice.energy
        rating, why = None, ""
        if len(words) >= int(lang_rule.get("bad_if_mispronounced_at_least", 2)):
            rating, why = "Bad", f"{len(words)} mispronounced words: " + ", ".join(words[:4])
        elif energy == "lethargic" and lang_rule.get("lethargic_voice"):
            rating, why = lang_rule["lethargic_voice"], "lethargic voice"
        elif words:
            rating, why = "Average", "mispronounced " + words[0]
        elif energy == "low" and lang_rule.get("low_energy_voice"):
            rating, why = lang_rule["low_energy_voice"], "low-energy voice"
        if rating and _lower(lang, rating, why):
            lang.improvement = lang.improvement or f"Correct this in the agent's speech: {why}."
            lang.faults = lang.faults or [why]
    ces_rule = rules.get("ces_required") or {}
    target = by_key.get(ces_rule.get("criterion", "escalation"))
    if target is not None and ces_rule.get("enabled") and ces_offered(notes) is False:
        why = "the agent did not offer the CES transfer (IVR rating) at the end of the call"
        if _lower(target, ces_rule.get("rating", "Bad"), why):
            target.improvement = target.improvement or "Before closing, ask to transfer the call to the IVR for the CES rating."
            target.faults = [*target.faults, why]


def ces_offered(notes: ListeningNotes) -> Optional[bool]:
    """Did the agent offer the CES transfer (the IVR rating) near the end of the call (rubric.yaml fact_rules.ces_required)?
    None = cannot tell or the rule does not apply: recording cut off, call disconnected, outbound call (if inbound_only)."""
    rule = config.FACT_RULES.get("ces_required") or {}
    if not notes.recording_complete or any(e.type == "call_disconnected" for e in notes.events):
        return None
    if rule.get("inbound_only", True) and notes.call_direction != "inbound":
        return None
    agent_turns = [t.text for t in notes.transcript if t.speaker == "Agent"][-int(rule.get("last_agent_turns", 6)):]
    if not agent_turns:
        return None
    patterns = [re.compile(p, re.IGNORECASE) for p in rule.get("offer_patterns") or []]
    return any(p.search(text) for p in patterns for text in agent_turns)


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
    """kb_sections: the scenarios and knowledge base sections sent with the call (build_kb_message).
    In 'full' mode the whole knowledge base was in the system prompt as well."""
    review: list[str] = []
    kb_sections = kb_sections or []
    full_kb = kb_in_system_prompt()
    all_kb = {s.id.lower(): s for s in kb.all_sections()}
    sent_kb = {s.id.lower() for s in kb_sections} | ({s.id.lower() for s in kb.load()[0]} if full_kb else set())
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
        if ev.rating == "Good" and ev.faults and not config.FACT_RULES.get("good_requires_no_faults"):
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

    apply_fact_rules(notes, results)
    _apply_qa_satisfaction_rule(results)
    review += _consistency_checks(notes, {r.key: r.rating for r in results})
    if notes.audio_quality == "poor":
        review.append("Poor audio quality.")
    if not notes.recording_complete:
        review.append("Recording appears incomplete (starts mid-call or is cut off).")
    if scoring.reviewer_note:
        review.append(f"AI note: {scoring.reviewer_note}")

    call_type = scoring.call_type if scoring.call_type in config.CALL_TYPES else "Other"
    kb_used = list(kb_sections)
    if full_kb:  # full mode: also list the knowledge base sections the scores actually cited
        cited = dict.fromkeys(q.section_id.lower() for c in results for q in c.kb_evidence if q.verified)
        kb_used += [all_kb[r] for r in cited if all_kb[r] not in kb_used]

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
    kb_message, kb_sections, unknown = build_kb_message(notes.kb_sections, notes.scenario_ids)
    if unknown:
        logger.info("[%s] ignored unknown knowledge base ids: %s", audio.file_name, unknown)
    scoring = await run_scoring(audio, notes, scoring_prompt, kb_message, usage)
    return EvaluationOutcome(
        result=build_result(meta, audio, notes, scoring, kb_sections),
        usage=summarize_usage(usage, audio.duration_seconds),
        prompt_version=prompt_version(listening_prompt, scoring_prompt),
        models={"listening": config.LISTENING_MODEL, "scoring": config.SCORING_MODEL},
    )
