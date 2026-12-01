"""
Saving the GoZayaan QA evaluator's scores for a recording (used by the API and calibrate.py).

A review does two things:
  1. It is the ground truth the AI is measured against (GET /qc/reports/calibration).
  2. With use_as_reference, the call is added to knowledge/reference_calls.jsonl, which is
     shown to the AI as an example of how GoZayaan QA scores. This is the quickest way to
     make the AI copy the QA team's strictness.
"""
import json
from typing import Optional

import config
import db

VALID_POINTS = set(config.SCORES.values())


class ReviewError(ValueError):
    pass


def save_review(recording_id: str, evaluator: str, scores: dict[str, float], remarks: Optional[str] = None,
                areas_of_improvement: Optional[str] = None, call_type: Optional[str] = None,
                comment: Optional[str] = None, evaluation_id: Optional[str] = None,
                use_as_reference: bool = False) -> dict:
    unknown = set(scores) - set(config.CRITERION_BY_KEY)
    if unknown:
        raise ReviewError(f"Unknown criteria: {', '.join(sorted(unknown))}. Valid keys: {', '.join(config.CRITERION_BY_KEY)}.")
    bad = {k: v for k, v in scores.items() if float(v) not in VALID_POINTS}
    if bad:
        raise ReviewError(f"Scores must be one of {sorted(VALID_POINTS)}; got {bad}.")

    evaluation_id = evaluation_id or db.latest_evaluation_id(recording_id)
    evaluation = db.get_evaluation(evaluation_id) if evaluation_id else None
    if evaluation_id and (evaluation is None or evaluation["recording_id"] != recording_id):
        raise ReviewError(f"Evaluation {evaluation_id} does not belong to recording {recording_id}.")

    full = {k: float(v) for k, v in scores.items()}
    missing = [c.key for c in config.CRITERIA if c.key not in full]
    if missing:
        if not evaluation or not evaluation.get("result"):
            raise ReviewError(f"Scores missing for {', '.join(missing)} and there is no AI evaluation to take them from.")
        ai = {c["key"]: float(c["score"]) for c in evaluation["result"]["criteria"]}
        full.update({k: ai[k] for k in missing})  # untouched criteria = the evaluator agreed with the AI

    review = {
        "evaluation_id": evaluation_id, "evaluator": evaluator, "scores": full, "total_score": sum(full.values()),
        "remarks": remarks, "areas_of_improvement": areas_of_improvement, "call_type": call_type,
        "comment": comment, "use_as_reference": use_as_reference,
    }
    previous = db.get_review(recording_id)
    db.upsert_review(recording_id, review)

    if use_as_reference:
        summary = (evaluation or {}).get("result", {}) or {}
        _append_reference({
            "recording_id": recording_id,
            "call_type": call_type or summary.get("call_type"),
            "summary": summary.get("call_summary", ""),
            "scores": full,
            "total_score": review["total_score"],
            "areas_of_improvement": areas_of_improvement,
            "comment": comment,
        })
    elif previous and previous["use_as_reference"]:
        _append_reference({"recording_id": recording_id, "removed": True})
    return db.get_review(recording_id)


def _append_reference(entry: dict) -> None:
    config.REFERENCE_CALLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(config.REFERENCE_CALLS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
