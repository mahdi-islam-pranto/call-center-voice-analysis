"""
Pydantic models.

LLM output models (what Gemini must return) are separate from the API models:
scores, totals, evidence verification and review flags are computed in code,
never taken from the model.

Field order matters: Gemini writes fields in schema order, so the evidence and
reason come BEFORE the rating they justify.
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

Speaker = Literal["Agent", "Customer", "Other"]
Rating = Literal["Good", "Average", "Bad"]

EventType = Literal[
    "hold",
    "dead_air",
    "agent_interrupts_customer",
    "agent_asks_for_info_already_given",
    "colleague_consultation",
    "transfer_for_help",
    "customer_asks_for_supervisor",
    "escalation_to_team",
    "customer_frustration",
    "empathy_or_apology",
    "promise_or_commitment",
    "callback_promised",
    "call_disconnected",
]


# ---------------------------------------------------------------------------
# Pass 1 - listening notes (observation only, no scoring)
# ---------------------------------------------------------------------------


class TranscriptTurn(BaseModel):
    t: str = Field(description="Start time of the turn from the start of the recording, MM:SS.")
    speaker: Speaker = Field(description="Agent (the GoZayaan representative), Customer, or Other (IVR, colleague, hold message).")
    text: str = Field(description="Verbatim words in the language spoken: Bangla in Bangla script, English words as spoken.")


class CallEvent(BaseModel):
    t: str = Field(description="MM:SS")
    type: EventType
    duration_seconds: Optional[int] = Field(default=None, description="For hold / dead_air: how long it lasted.")
    detail: str = Field(description="One short factual sentence.")


class AgentClaim(BaseModel):
    t: str = Field(description="MM:SS")
    claim: str = Field(description="A factual statement the agent made (price, fee, rule, process, timeline, availability), in English, numbers exact.")
    checked_first: bool = Field(description="True if the agent checked the system before saying it; false if it was stated without checking.")


class PronunciationCheck(BaseModel):
    word: str = Field(description="The word as it should be said, e.g. 'Air Astra'.")
    t: str = Field(description="MM:SS of (one of) the times the agent said it.")
    said_as: str = Field(description="How the agent ACTUALLY said it, in simple phonetic Latin letters, e.g. 'eer astra'.")
    mispronounced: bool = Field(description="True only if a vowel or consonant is clearly wrong compared with the standard pronunciation.")


class VoiceDelivery(BaseModel):
    energy: Literal["energetic", "normal", "low", "lethargic"] = Field(description="How lively the agent's voice is, from the audio.")
    pace: Literal["too slow", "appropriate", "too fast", "uneven"]
    tone: str = Field(description="The agent's tone across the call, e.g. 'warm and patient', 'flat', 'rushed'.")
    accent: str = Field(description="Standard Bangla or regional, consistent or not.")
    pronunciation_check: list[PronunciationCheck] = Field(
        default_factory=list,
        description="10-20 key words the agent said: the salutation, the brand, every airline / hotel / place name, "
        "the main English travel terms, and EVERY word on the QA watch list that the agent said.",
    )
    filler_phrases: list[str] = Field(
        default_factory=list, description="Words or phrases the agent repeats as habit, with a rough count, e.g. 'চেক করছি (x5, while still talking)'."
    )


class ListeningNotes(BaseModel):
    agent_name: Optional[str] = Field(default=None, description="The agent's name if they say it.")
    call_direction: Literal["inbound", "outbound", "unclear"]
    customer_intent: str = Field(description="1-2 sentences in English: what the customer (or the outbound call) needed.")
    booking_reference: Optional[str] = Field(default=None, description="Booking ID if spoken (FB-... / HB-...), else null.")
    audio_quality: Literal["clear", "acceptable", "poor"]
    recording_complete: bool = Field(description="False if the recording starts mid-call or is cut off.")
    transcript: list[TranscriptTurn] = Field(description="The COMPLETE call, turn by turn.")
    events: list[CallEvent] = Field(default_factory=list)
    agent_claims: list[AgentClaim] = Field(default_factory=list)
    kb_sections: list[str] = Field(
        default_factory=list,
        description="IDs from the knowledge base table of contents (e.g. 'F.3', 'R.3') covering every product, policy "
        "or process discussed in the call - what the customer asked about AND what the agent explained. Usually 2-8.",
    )
    scenario_ids: list[str] = Field(
        default_factory=list,
        description="1-3 scenario IDs from the CE scenario guide list (e.g. 'SFS.2') that this call is an example of - "
        "the customer's main request first. Empty only if no scenario fits.",
    )
    voice: VoiceDelivery
    resolution_status: Literal["resolved", "pending_third_party", "pending_internal_team", "partially_resolved", "unresolved", "no_request"]
    resolution_note: str = Field(description="One sentence: the outcome of the call.")


# ---------------------------------------------------------------------------
# Pass 2 - scoring
# ---------------------------------------------------------------------------


class EvidenceQuote(BaseModel):
    t: str = Field(description="MM:SS of the transcript turn quoted.")
    speaker: Speaker
    quote: str = Field(description="Words copied EXACTLY from that transcript turn (a short excerpt).")


class KBQuote(BaseModel):
    section_id: str = Field(description="Knowledge base section ID, e.g. 'F.3'.")
    quote: str = Field(description="The sentence or table row copied EXACTLY from that section that states the rule.")


class CriterionScoring(BaseModel):
    criterion_key: str = Field(description="The criterion key exactly as in the scorecard, e.g. 'greeting'.")
    kb_evidence: list[KBQuote] = Field(
        default_factory=list,
        description="Product/Service Knowledge and Solution Explanation only: 0-3 exact quotes from the knowledge base "
        "sections that state the rule / fact / process the agent's words are compared with. Only quote text that "
        "really states it. Empty if no section covers the topic. Empty for the other criteria.",
    )
    faults: list[str] = Field(
        description="Every fault or coaching point a strict GoZayaan QA would raise for this criterion, each with its "
        "timestamp, after checking every 'look for' item, every calibration ruling and the scenario checklist for this "
        "criterion. Empty ONLY if there is genuinely nothing to coach."
    )
    evidence: list[EvidenceQuote] = Field(
        description="1-3 verbatim transcript quotes the score is based on (the faults, or what the agent did well). "
        "Empty only if the score rests on something ABSENT."
    )
    reason: str = Field(
        description="1-3 sentences for the QA evaluator: what the agent did or failed to do, with timestamps, and why that gives this score."
    )
    rating: Rating
    improvement: Optional[str] = Field(
        default=None, description="If not Good: what the agent should have said or done instead (one sentence). Null if Good."
    )
    confidence: Literal["high", "medium", "low"]


class ScenarioStep(BaseModel):
    scenario_id: str = Field(description="The scenario the step belongs to, e.g. 'SFS.2'.")
    step: str = Field(description="The 'How to handle' step, in short English (e.g. 'told the customer the refund reaches the original payment method in 3-5 working days').")
    status: Literal["done", "partly", "missed", "wrong", "not_applicable"] = Field(
        description="done = the agent did / said it; partly = incomplete or vague; missed = needed but not done; "
        "wrong = the agent said or did something different from the step; not_applicable = the call did not need it."
    )
    t: Optional[str] = Field(default=None, description="MM:SS where the agent did it (or should have), if any.")
    note: str = Field(description="What the agent actually said or did, briefly.")


class ScoringOutput(BaseModel):
    scenario_checklist: list[ScenarioStep] = Field(
        default_factory=list,
        description="Every 'How to handle' step of the matched scenario(s) (except the greeting / CES / closing steps), "
        "checked against the call, in order. Empty only if no scenario was given.",
    )
    criteria: list[CriterionScoring] = Field(description="Exactly one entry per criterion, in scorecard order.")
    call_type: str = Field(description="One of the GoZayaan call types listed in the instructions.")
    call_summary: str = Field(description="2-3 sentences: what the call was about and how the agent handled it.")
    areas_of_improvement: str = Field(
        description="What the QA would write in the 'Areas Of Improvements' column: the 1-3 most important points, short and specific. Empty if none."
    )
    reviewer_note: Optional[str] = Field(default=None, description="Anything a human QA should double-check (unclear audio, unsure judgement). Null if nothing.")


# ---------------------------------------------------------------------------
# API models
# ---------------------------------------------------------------------------


class VerifiedQuote(EvidenceQuote):
    verified: bool = Field(description="True if the quote was found in the transcript.")


class VerifiedKBQuote(KBQuote):
    section_title: Optional[str] = None
    verified: bool = Field(description="True if the quote was found in that knowledge base section.")


class CriterionResult(BaseModel):
    key: str
    name: str
    score: float = Field(description="1 (Good), 0.5 (Average) or 0 (Bad).")
    rating: Rating
    reason: str
    faults: list[str] = Field(default_factory=list, description="What the agent did wrong on this criterion, with timestamps.")
    evidence: list[VerifiedQuote]
    kb_evidence: list["VerifiedKBQuote"] = Field(
        default_factory=list, description="Knowledge base text the score relies on (Product/Service Knowledge, Solution Explanation)."
    )
    improvement: Optional[str] = None
    confidence: str


class KBSectionRef(BaseModel):
    id: str
    title: str


class QCResult(BaseModel):
    """One call's QC, shaped like a row of GoZayaan's QC sheet plus evidence."""
    recording_id: Optional[str]
    agent_name: Optional[str]
    agent_id: Optional[str]
    call_date: Optional[str]
    qc_by: str = "AI"
    criteria: list[CriterionResult]
    total_score: float
    max_score: float
    booking_reference: Optional[str]
    call_type: str
    areas_of_improvement: str
    call_summary: str
    call_direction: str
    duration_seconds: Optional[float]
    needs_review: bool
    review_reasons: list[str]
    knowledge_base_sections: list[KBSectionRef] = Field(
        default_factory=list, description="GoZayaan knowledge base sections the AI checked this call against."
    )
    transcript: list[TranscriptTurn]
    events: list[CallEvent]
    voice: VoiceDelivery


class Evaluation(BaseModel):
    id: str
    status: Literal["queued", "processing", "completed", "failed"]
    recording_id: Optional[str]
    agent_name: Optional[str]
    agent_id: Optional[str]
    call_date: Optional[str]
    file_name: Optional[str]
    created_at: str
    completed_at: Optional[str] = None
    error: Optional[str] = None
    prompt_version: Optional[str] = None
    models: Optional[dict] = None
    usage: Optional[dict] = None
    result: Optional[QCResult] = None


class HumanReviewIn(BaseModel):
    """Scores from GoZayaan's QA evaluator for a recording. Used to measure and improve the AI."""
    evaluator: str = Field(description="Name of the QA evaluator.")
    scores: dict[str, float] = Field(description="criterion key -> 1, 0.5 or 0. Criteria left out are taken from the AI's evaluation.")
    remarks: Optional[str] = Field(default=None, description="Remarks column (e.g. booking ID).")
    areas_of_improvement: Optional[str] = None
    call_type: Optional[str] = None
    comment: Optional[str] = Field(default=None, description="Why the evaluator disagrees with the AI, if they do. This is what improves the AI.")
    evaluation_id: Optional[str] = Field(default=None, description="The AI evaluation reviewed. Defaults to the latest one for the recording.")
    use_as_reference: bool = Field(
        default=False, description="Add this call to the reference calls the AI learns GoZayaan's scoring style from."
    )
