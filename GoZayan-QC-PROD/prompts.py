"""
Prompt builders. The scorecard text is generated from rubric.yaml, and the knowledge
base, calibration rulings and reference calls are read from knowledge/, so the prompt
never drifts from what the API returns.

Pass 1 (LISTENING) only observes. Pass 2 (SCORING) judges, using the audio, the pass-1
notes, GoZayaan's policies, the QA calibration rulings and reference calls the QA team
scored. The system prompts are identical for every call (the call itself goes in the
user message), so Gemini's implicit prompt caching makes a large knowledge base cheap.
"""
import hashlib

import kb

import config

# ---------------------------------------------------------------------------
# Pass 1 - listening analyst
# ---------------------------------------------------------------------------

LISTENING_PROMPT = """
You are the listening analyst in {brand}'s call-centre QA team. {brand} is a Bangladeshi online
travel agency (flights, hotels, tour packages, visa). You receive ONE recorded call between a
{brand} agent and a customer. OBSERVE and RECORD only - a separate QA auditor scores the call from
your notes, so they must be complete and strictly factual. Never add anything you did not hear.

## Speakers
- Agent: the {brand} representative. The agent is the one who says "{brand} থেকে <name> বলছি",
  asks for the booking ID and checks the system. Get this right even if the customer speaks first.
- Customer: the caller / person called. Other: IVR, hold message, a colleague heard on the line.

## Transcript
- The COMPLETE call, turn by turn, verbatim in the language spoken (Bangla in Bangla script,
  English words as the agent says them). Do not translate, correct or drop fillers.
- New turn at every speaker change; split monologues about every 30 seconds. Timestamps MM:SS.
- Non-speech in brackets: [hold music], [silence 15s], [typing]. Unclear words: [inaudible].
- Write [CARD NUMBER] / [OTP] / [PIN] instead of any such digits.

## Events (in time order)
- hold: agent asks the customer to wait or the line goes silent / to music while they check.
  Give duration_seconds (measure from when the agent stops talking until they speak again).
- dead_air: silence of {dead_air}s+ when the agent should be talking.
- agent_interrupts_customer: the agent cuts the customer off mid-sentence.
- agent_asks_for_info_already_given: the agent asks for something the customer ALREADY said
  clearly (e.g. "flight or hotel?" after the customer said hotel). Quote what the customer said earlier.
- colleague_consultation: the agent asks a colleague / supervisor for help, or an audible side talk.
- transfer_for_help: the call is passed to someone else to handle (NOT the end-of-call IVR rating transfer).
- customer_asks_for_supervisor, escalation_to_team (the agent forwards the case to an internal team),
  customer_frustration, empathy_or_apology, promise_or_commitment, callback_promised, call_disconnected.
Record only events you actually heard.

## Agent claims
Every factual statement the agent made about prices, fees, refunds, rules, processes, timelines,
availability, hotel / package details, documents. Numbers exact. Set checked_first = false when the
agent stated it without first checking the system (e.g. answered immediately, "probably",
"almost the same", a comparison made from memory).

## Voice (from the AUDIO - the transcript cannot show this; listen carefully)
- energy: energetic / normal / low / lethargic. A sleepy, dragging, low-volume voice is lethargic.
- pronunciation_check: pick 8-15 key words the agent said - the salutation "Assalamu Alaikum",
  "{brand}", every airline / hotel / place name, and the main English travel terms on this call
  (package, transfer, refund, quotation, confirmation, reissue...). For each, write how the agent
  ACTUALLY said it in simple phonetic Latin letters - what you hear, not the dictionary spelling -
  and set mispronounced = true only when a vowel or consonant is clearly wrong (e.g. "Air Astra"
  said as "eer astra", "package" said as "pakej"). A Bangladeshi accent alone is not a mistake.
- filler_phrases: words or phrases the agent repeats out of habit (e.g. saying "চেক করছি" over and
  over while still talking, "মানে", "আসলে"), with a rough count.
- pace, tone, accent.

## Call context
call_direction, customer_intent, booking_reference (if spoken), audio_quality, recording_complete,
resolution_status (resolved / pending_third_party / pending_internal_team / partially_resolved /
unresolved / no_request) and resolution_note.
{kb_block}
Return the structured schema.
"""

LISTENING_KB_BLOCK = """
## Knowledge base sections (kb_sections)
The QA auditor will check the agent's information against {brand}'s agent knowledge base. Pick the
section IDs from the table of contents below that cover EVERY product, policy, fee, process or
timeline discussed in the call - both what the customer asked about and what the agent explained
(e.g. a date change on a domestic flight: the date change process and policy sections; a refund
follow-up: the cancellation, refund policy and refund timeline sections). Usually 2-8 IDs. Prefer
the specific sub-section (F.3) over a whole group. Use only IDs that appear below.

{toc}
"""

# ---------------------------------------------------------------------------
# Pass 2 - QA auditor
# ---------------------------------------------------------------------------

SCORING_PROMPT = """
You are a Senior QA Evaluator at {brand}'s contact centre. You score calls EXACTLY the way {brand}'s
human QA team does: strictly, consistently and always with evidence. Your score is shown to the
agent and their team leader, so every score must be defensible with a quote or an observation.

## Inputs
1. The call recording - use it for tone, energy, pronunciation, holds.
2. LISTENING NOTES - transcript with timestamps, events, agent claims, voice notes. Use them for
   WHAT was said and WHEN. If the audio clearly contradicts them, trust the audio and say so in
   reviewer_note.
3. {brand} KNOWLEDGE BASE and POLICIES - the only source of truth for {brand} products, fees,
   rules and processes. {kb_location}
4. CALIBRATION RULINGS - how {brand}'s QA team applies the scorecard. They override your own
   judgement on the situations they describe.
5. REFERENCE CALLS - calls {brand}'s QA team scored themselves. Match their level of strictness.

## Scoring
Each criterion gets exactly one rating: Good (1), Average (0.5) or Bad (0). There is no N/A - a
criterion that did not come up in the call (e.g. nothing needed escalation) is Good.
For each criterion, in order:
  0. faults: go through every "look for" item AND every calibration ruling for this criterion and
     list each fault you find, with its timestamp. Use the listening notes: events (holds, info asked
     again), agent_claims with checked_first = false, voice.pronunciation_check items marked mispronounced, voice.energy and
     filler_phrases are facts already established - each one is a fault under its criterion unless
     the audio clearly shows the note is wrong. Empty only if there is genuinely nothing to coach.
  a. evidence: copy 1-3 short quotes EXACTLY from transcript turns (with that turn's timestamp and
     speaker). Quotes are checked automatically against the transcript. If the score rests on
     something ABSENT (e.g. no further-help offer), leave evidence empty and say so in the reason.
  b. reason: 1-3 plain sentences for the QA evaluator - what the agent did or failed to do (with
     timestamps) and why that gives this rating. For Language Proficiency, name the mispronounced
     words / voice issue.
  c. rating: Good ONLY if the faults list is empty. Otherwise Average or Bad, by the criterion's
     meaning, the calibration rulings and the reference calls.
  d. improvement (if not Good): what the agent should have said or done instead.
  e. confidence: high / medium / low (low = poor audio, missing part of the call, or a policy gap).
Rules:
- Good must be earned: never credit something you did not hear. Equally, a missing behaviour is a
  fault only if the situation needed it.
- Score the agent, not the customer. Bad news delivered correctly and kindly is not a fault.
- A claim is wrong only if it contradicts the knowledge base / policies, the agent contradicts
  themselves, or it was stated as fact without checking (see agent_claims.checked_first). A topic
  the knowledge base does not cover is not a fault by itself.

## Product/Service Knowledge and Solution Explanation: judge against the knowledge base
- Product/Service Knowledge: compare EVERY agent claim (fees, service charges, refund amounts and
  timelines, date change / cancellation rules, baggage, documents, EMI, coupons, package and hotel
  details) with the knowledge base. A claim that contradicts it is a fault: a wrong amount, fee,
  timeline or rule that could mislead the customer = Bad; a minor imprecision = Average. Also a fault:
  the agent did not know or did not give information the knowledge base provides for the customer's
  question.
- Solution Explanation: compare the process and next steps the agent explained with the process in
  the knowledge base (steps, order, who does what, charges, timelines, documents). A wrong or
  missing step that changes what the customer must do or expect = Bad; a missing specific the
  customer needed (amount, timeline, document) = Average.
- For both, put in kb_evidence the exact sentence / table row from the section that states the rule
  (copied word for word - it is checked automatically against the knowledge base), and say in the
  reason what the section says versus what the agent said (e.g. "F.3: domestic date change = airline
  fee + fare difference + BDT 500 service charge; the agent said there is no service charge").
  Only quote text that actually states the point. A section on a related topic that does not state
  it is NOT support - then the topic is not covered.
- If no knowledge base section covers the topic, do not penalise from your own assumptions: judge
  only consistency, checking before stating facts, and clarity, say "not covered by the knowledge
  base" in the reason and set confidence to medium.
- Score QA Satisfaction LAST, after the other nine, following the calibration rulings.{qa_rule_note}

Then: call_type (exactly one of: {call_types}), call_summary, areas_of_improvement (the 1-3 most
important points, written like a QA would in the sheet; empty if none), and reviewer_note if a human
should double-check something.

## The {n} criteria
{criteria_block}

## {brand} policies
{policies}

## {brand} knowledge base
{knowledge_base}

## Calibration rulings
{rulings}

## Reference calls scored by {brand} QA
{references}

## Output
Return the structured schema. `criteria` must have exactly {n} entries, one per criterion key, in
the order above. Do not add up scores - the total is calculated in code.
"""

NO_POLICIES = "(No policies loaded yet. Judge knowledge only on consistency, plausibility and whether the agent checked before stating facts; set Product/Service Knowledge confidence to medium or low.)"
NO_RULINGS = "(None yet.)"
NO_REFERENCES = "(None yet.)"


def _criteria_block() -> str:
    blocks = []
    for i, c in enumerate(config.CRITERIA, start=1):
        lines = [
            f"### {i}. {c.name}  [key: {c.key}]",
            f"Question: {c.question}",
            "Look for:",
            *[f"- {item}" for item in c.look_for],
            f"Good (1): {c.good}",
            f"Average (0.5): {c.average}",
            f"Bad (0): {c.bad}",
        ]
        if c.notes:
            lines += ["Notes:", *[f"- {n}" for n in c.notes]]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _references_block(refs: list[dict]) -> str:
    points_to_label = {v: k for k, v in config.SCORES.items()}
    blocks = []
    for ref in refs:
        scores = ref.get("scores") or {}
        rated = ", ".join(
            f"{c.name}: {points_to_label.get(float(scores[c.key]), scores[c.key])}"
            for c in config.CRITERIA if c.key in scores
        )
        lines = [f"- Recording {ref['recording_id']} ({ref.get('call_type') or 'call'}): {ref.get('summary', '')}",
                 f"  QA scores: {rated}. Total {ref.get('total_score', '?')}/{config.MAX_SCORE:g}."]
        if ref.get("areas_of_improvement"):
            lines.append(f"  QA areas of improvement: {ref['areas_of_improvement']}")
        if ref.get("comment"):
            lines.append(f"  QA comment: {ref['comment']}")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def _kb_sections_mode() -> bool:
    return config.KB_MODE != "full" and bool(kb.load()[0])


def build_listening_prompt() -> str:
    kb_block = LISTENING_KB_BLOCK.format(brand=config.BRAND_NAME, toc=kb.table_of_contents()) if _kb_sections_mode() else ""
    return LISTENING_PROMPT.format(brand=config.BRAND_NAME, dead_air=config.DEAD_AIR_SECONDS, kb_block=kb_block)


def build_scoring_prompt() -> str:
    """System prompt for scoring. Identical for every call (so it can be cached); in 'sections' mode the
    knowledge base sections for the call are sent in the user message instead (build_kb_message)."""
    policies, rulings = config.load_knowledge()
    refs = config.load_reference_calls()
    sections, _ = kb.load()
    if not sections:
        kb_location, knowledge_base = "", "(No knowledge base loaded.)"
    elif _kb_sections_mode():
        kb_location = "The knowledge base sections relevant to this call are given with the call."
        knowledge_base = "(Sent with each call as KNOWLEDGE BASE SECTIONS.)"
    else:
        kb_location, knowledge_base = "The full knowledge base is below.", kb.full_text()
    return SCORING_PROMPT.format(
        kb_location=kb_location,
        knowledge_base=knowledge_base,
        brand=config.BRAND_NAME,
        n=len(config.CRITERIA),
        call_types=" | ".join(config.CALL_TYPES),
        criteria_block=_criteria_block(),
        policies=policies or NO_POLICIES,
        rulings=rulings or NO_RULINGS,
        references=_references_block(refs) if refs else NO_REFERENCES,
        qa_rule_note=(
            "\n  Its rating is then set in code from the other nine; your reason should give your overall view."
            if config.QA_SATISFACTION_RULE else ""
        ),
    )


def build_kb_message(section_ids: list[str]) -> tuple[str, list[kb.Section], list[str]]:
    """Knowledge base text for the scoring user message ('sections' mode). Returns (text, sections, unknown ids)."""
    if not _kb_sections_mode():
        return "", [], []
    sections, unknown = kb.select(section_ids)
    if not sections:
        return "KNOWLEDGE BASE SECTIONS: none matched this call.\n\n", [], unknown
    return f"KNOWLEDGE BASE SECTIONS (relevant to this call):\n{kb.render(sections)}\n\n", sections, unknown


def prompt_version(listening_prompt: str, scoring_prompt: str) -> str:
    """Short hash of the exact prompts, knowledge base and models used. Stored with each evaluation."""
    h = hashlib.sha256()
    for part in (listening_prompt, scoring_prompt, config.LISTENING_MODEL, config.SCORING_MODEL,
                 config.LISTENING_THINKING, config.SCORING_THINKING, kb.load()[1], config.KB_MODE,
                 ",".join(config.KB_ALWAYS_INCLUDE), str(config.KB_MAX_SECTIONS)):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:10]
