"""
Runtime settings (.env) and loaders for the files that define how calls are judged:

    rubric.yaml                        the 10 criteria, score meanings, call types
    knowledge/*.md                     GoZayaan policies + QA calibration rulings
    knowledge/reference_calls.jsonl    calls the QA team scored, used as examples

Everything that changes the AI's judgement lives in those files, not in code,
so improving the AI = editing them. prompts.prompt_version() hashes the resulting
prompts; it is stored with every evaluation so accuracy can be compared before and
after a change. Knowledge files are re-read for every call; restart after editing rubric.yaml.
"""
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

BRAND_NAME = os.environ.get("QC_BRAND_NAME", "GoZayaan")

# Pass 1 = listening (transcript, events, voice), pass 2 = scoring.
LISTENING_MODEL = os.environ.get("QC_LISTENING_MODEL", "gemini-3.1-flash-lite")
SCORING_MODEL = os.environ.get("QC_SCORING_MODEL", "gemini-3.5-flash")
LISTENING_THINKING = os.environ.get("QC_LISTENING_THINKING", "low")
SCORING_THINKING = os.environ.get("QC_SCORING_THINKING", "medium")
TEMPERATURE = os.environ.get("QC_TEMPERATURE", "").strip()  # blank = model default (recommended for Gemini 3+)
LLM_RETRIES = int(os.environ.get("QC_LLM_RETRIES", "2"))
# Seconds before a model request is abandoned and retried (a hung request otherwise blocks a worker slot for good).
LLM_TIMEOUT = float(os.environ.get("QC_LLM_TIMEOUT", "300"))

# Who runs each pass:
#   gemini     - Google Gemini API (GOOGLE_API_KEY). Audio and text.
#   openrouter - OpenRouter (OPENROUTER_API_KEY), e.g. qwen/qwen3.8-omni-flash. Audio only with an audio model.
#   openai     - OpenAI API (OPENAI_API_KEY), e.g. gpt-6-luna. Text only, so scoring only, with QC_SCORING_AUDIO=false.
PROVIDERS = ("gemini", "openrouter", "openai")
AUDIO_PROVIDERS = ("gemini", "openrouter")
LISTENING_PROVIDER = os.environ.get("QC_LISTENING_PROVIDER", "gemini").strip().lower() or "gemini"
SCORING_PROVIDER = os.environ.get("QC_SCORING_PROVIDER", "gemini").strip().lower() or "gemini"
# true = the scoring pass gets the recording as well as the listening notes (the original behaviour).
# false = it scores from the listening notes only (transcript, events, voice notes): text-only, far fewer input
# tokens, and any text model can score. Tone, energy and pronunciation then come from the listening pass alone.
SCORING_AUDIO = os.environ.get("QC_SCORING_AUDIO", "true").strip().lower() in ("1", "true", "yes")
OPENROUTER_BASE_URL = os.environ.get("QC_OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
# Upper limit on reply tokens for OpenAI / OpenRouter models (blank = the provider's default).
MAX_OUTPUT_TOKENS = int(os.environ.get("QC_MAX_OUTPUT_TOKENS", "32000") or 0) or None


def model_setup_errors(listening_provider: str, scoring_provider: str, scoring_audio: bool) -> list[str]:
    """What is wrong with a provider combination (empty = fine)."""
    errors = [f"Unknown provider '{p}' (use one of: {', '.join(PROVIDERS)})."
              for p in dict.fromkeys((listening_provider, scoring_provider)) if p not in PROVIDERS]
    if listening_provider in PROVIDERS and listening_provider not in AUDIO_PROVIDERS:
        errors.append(f"The listening pass needs an audio model: QC_LISTENING_PROVIDER cannot be '{listening_provider}'.")
    if scoring_audio and scoring_provider in PROVIDERS and scoring_provider not in AUDIO_PROVIDERS:
        errors.append(f"'{scoring_provider}' models are used text-only here: set QC_SCORING_AUDIO=false to score with them.")
    return errors


_errors = model_setup_errors(LISTENING_PROVIDER, SCORING_PROVIDER, SCORING_AUDIO)
if _errors:
    raise ValueError(".env model settings: " + " ".join(_errors))


@dataclass(frozen=True)
class ModelSpec:
    """One pass's model. audio = the recording is sent with the request."""
    provider: str
    model: str
    thinking: str = ""
    audio: bool = True

    def label(self) -> str:
        return f"{self.provider}:{self.model}" + ("" if self.audio else " (text-only)") + (f" [{self.thinking}]" if self.thinking else "")


LISTENING = ModelSpec(LISTENING_PROVIDER, LISTENING_MODEL, LISTENING_THINKING, True)
SCORING = ModelSpec(SCORING_PROVIDER, SCORING_MODEL, SCORING_THINKING, SCORING_AUDIO)

MAX_CONCURRENT_CALLS = int(os.environ.get("QC_MAX_CONCURRENCY", "4"))
MAX_UPLOAD_MB = int(os.environ.get("QC_MAX_UPLOAD_MB", "20"))
MAX_BATCH_FILES = int(os.environ.get("QC_MAX_BATCH_FILES", "50"))

# Comma-separated keys the wallboard must send in the X-API-Key header. Empty = no auth (local dev only).
API_KEYS = {k.strip() for k in os.environ.get("QC_API_KEYS", "").split(",") if k.strip()}
# true = the web app at / works without a key (the server authenticates it with a cookie).
# Anyone who can open the page can then use it, so restrict access to the server itself (VPN / firewall / proxy login).
WEB_APP_OPEN = os.environ.get("QC_WEB_APP_OPEN", "true").strip().lower() in ("1", "true", "yes")

DATA_DIR = Path(os.environ.get("QC_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "qc.db"
RECORDINGS_DIR = DATA_DIR / "recordings"  # kept so a call can be re-scored after the rules improve
# Only the newest N recordings are kept on disk (older ones are deleted; their evaluations stay in the DB,
# but can no longer be played back or re-scored). Recordings still queued/processing are never deleted. 0 = keep all.
MAX_STORED_RECORDINGS = int(os.environ.get("QC_MAX_STORED_RECORDINGS", "20"))


def _price(name: str) -> Optional[float]:
    value = os.environ.get(name, "").strip()
    return float(value) if value else None


# Prices in USD per 1M tokens, per pass (copy them from the provider's pricing page for the models above).
# Blank = tokens are still saved, but no cost is calculated. AUDIO_INPUT blank = same as INPUT.
# Gemini does not report audio tokens separately, so they are estimated at AUDIO_TOKENS_PER_SECOND
# (OpenRouter's count is used when it reports one). A text-only scoring pass has no audio tokens.
PRICES: dict[str, dict[str, Optional[float]]] = {
    p: {"input": _price(f"QC_{p.upper()}_PRICE_INPUT"),
        "audio_input": _price(f"QC_{p.upper()}_PRICE_AUDIO_INPUT"),
        "output": _price(f"QC_{p.upper()}_PRICE_OUTPUT")}
    for p in ("listening", "scoring")
}
AUDIO_TOKENS_PER_SECOND = 32
KNOWLEDGE_DIR = Path(os.environ.get("QC_KNOWLEDGE_DIR", BASE_DIR / "knowledge"))
RUBRIC_PATH = BASE_DIR / "rubric.yaml"
REFERENCE_CALLS_PATH = KNOWLEDGE_DIR / "reference_calls.jsonl"
MAX_REFERENCE_CALLS = int(os.environ.get("QC_MAX_REFERENCE_CALLS", "30"))

# GoZayaan agent knowledge base (large) - used for Product/Service Knowledge and Solution Explanation.
#   sections: the listening pass picks the relevant sections; only those are sent (default, cheap)
#   full:     the whole knowledge base is sent with every call
KB_PATH = KNOWLEDGE_DIR / os.environ.get("QC_KB_FILE", "knowledge_base.md")
KB_MODE = os.environ.get("QC_KB_MODE", "sections").strip().lower()
KB_ALWAYS_INCLUDE = [s.strip() for s in os.environ.get("QC_KB_ALWAYS_INCLUDE", "A.9,R.1,R.3").split(",") if s.strip()]
KB_MAX_SECTIONS = int(os.environ.get("QC_KB_MAX_SECTIONS", "10"))
# GoZayaan CE Scenario Library & Handling Guide (knowledge/scenario_guide.md, made by import_scenarios.py):
# the expected handling of each call type. The listening pass names the scenario(s) the call matches
# and the scoring pass checks the agent's handling against their steps. Blank = not used.
SCENARIO_PATH = KNOWLEDGE_DIR / os.environ.get("QC_SCENARIO_FILE", "scenario_guide.md")
MAX_SCENARIOS = int(os.environ.get("QC_MAX_SCENARIOS", "3"))

# A hold at least this long is reported as a long hold.
LONG_HOLD_SECONDS = 60
DEAD_AIR_SECONDS = 8


# ---------------------------------------------------------------------------
# Rubric
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Criterion:
    key: str
    name: str
    question: str
    look_for: list[str]
    good: str
    average: str
    bad: str
    notes: list[str] = field(default_factory=list)


def _load_rubric() -> tuple[list[Criterion], dict[str, float], list[str], dict]:
    data = yaml.safe_load(RUBRIC_PATH.read_text(encoding="utf-8"))
    rule = data.get("qa_satisfaction_rule") or {}
    rule = rule if rule.get("enabled") and rule.get("criterion") in {c["key"] for c in data["criteria"]} else {}
    criteria = [Criterion(**{**c, "notes": c.get("notes") or []}) for c in data["criteria"]]
    keys = [c.key for c in criteria]
    if len(set(keys)) != len(keys):
        raise ValueError("rubric.yaml: criterion keys must be unique.")
    scores = {label: float(v) for label, v in data["scores"].items()}
    call_types = list(data.get("call_types") or ["Other"])
    if "Other" not in call_types:
        call_types.append("Other")
    return criteria, scores, call_types, rule


CRITERIA, SCORES, CALL_TYPES, QA_SATISFACTION_RULE = _load_rubric()


def _load_fact_rules() -> tuple[dict, list[dict]]:
    """rubric.yaml: fact_rules (applied in code after scoring) and pronunciation_watch_list."""
    data = yaml.safe_load(RUBRIC_PATH.read_text(encoding="utf-8"))
    watch = []
    for w in data.get("pronunciation_watch_list") or []:
        wrong = [re.compile(p, re.IGNORECASE) for p in (w.get("wrong") or [])]
        watch.append({"word": w["word"], "correct": w.get("correct") or "", "heard_wrong": w.get("heard_wrong") or [],
                      "wrong": wrong})
    return data.get("fact_rules") or {}, watch


FACT_RULES, PRONUNCIATION_WATCH_LIST = _load_fact_rules()
CRITERION_BY_KEY = {c.key: c for c in CRITERIA}
MAX_SCORE = len(CRITERIA) * max(SCORES.values())


# ---------------------------------------------------------------------------
# Knowledge base and reference calls
# ---------------------------------------------------------------------------


def _clean_markdown(text: str) -> str:
    """Drops // comment lines, blank lines, and headings with nothing under them."""
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("//")]
    kept = []
    for i, line in enumerate(lines):
        is_heading = line.lstrip().startswith("#")
        next_is_content = i + 1 < len(lines) and not lines[i + 1].lstrip().startswith("#")
        if not is_heading or next_is_content:
            kept.append(("\n" if is_heading and kept else "") + line)
    return "\n".join(kept).strip()


def load_knowledge() -> tuple[str, str]:
    """Returns (policies, calibration rulings). Every .md file except the rulings counts as policy."""
    policies, rulings = [], ""
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        if path.resolve() in (KB_PATH.resolve(), SCENARIO_PATH.resolve()):
            continue  # the knowledge base and the scenario guide are handled by kb.py
        text = _clean_markdown(path.read_text(encoding="utf-8"))
        if not text:
            continue
        if path.name == "calibration_rulings.md":
            rulings = text
        else:
            policies.append(text)
    return "\n\n".join(policies), rulings


def load_reference_calls() -> list[dict]:
    """Most recent MAX_REFERENCE_CALLS reference calls (one JSON object per line)."""
    if not REFERENCE_CALLS_PATH.exists():
        return []
    refs = {}
    for line in REFERENCE_CALLS_PATH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            ref = json.loads(line)
            refs.pop(ref["recording_id"], None)  # a later line for the same recording replaces the earlier one
            if not ref.get("removed"):
                refs[ref["recording_id"]] = ref
    return list(refs.values())[-MAX_REFERENCE_CALLS:]


def public_criteria() -> dict:
    return {
        "brand_name": BRAND_NAME,
        "scores": SCORES,
        "max_score": MAX_SCORE,
        "call_types": CALL_TYPES,
        "qa_satisfaction_rule": QA_SATISFACTION_RULE or None,
        "knowledge_base": {"file": KB_PATH.name, "exists": KB_PATH.exists(), "mode": KB_MODE,
                           "always_included_sections": KB_ALWAYS_INCLUDE,
                           "used_for": ["product_knowledge", "solution_explanation"]},
        "criteria": [
            {"key": c.key, "name": c.name, "question": c.question, "look_for": c.look_for,
             "good": c.good, "average": c.average, "bad": c.bad}
            for c in CRITERIA
        ],
        "models": {"listening": LISTENING_MODEL, "scoring": SCORING_MODEL},
    }
