"""
Reports built from the database:

  calibration_report  how closely the AI agrees with GoZayaan's human QA (the number to improve)
  agent_report        per-agent averages for the wallboard
  export_xlsx         the QC sheet in GoZayaan's own column layout, plus an evidence sheet
"""
from collections import Counter, defaultdict
from io import BytesIO
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import config
import db

LABEL_BY_POINTS = {v: k for k, v in config.SCORES.items()}
ORDER = {0.0: 0, 0.5: 1, 1.0: 2}


def score_label(points: Optional[float]) -> str:
    if points is None:
        return ""
    return f"{points:g} ({LABEL_BY_POINTS.get(float(points), '?')})"


# ---------------------------------------------------------------------------
# Calibration: AI vs human QA
# ---------------------------------------------------------------------------


def _weighted_kappa(pairs: list[tuple[float, float]]) -> Optional[float]:
    """Quadratic-weighted Cohen's kappa on Bad < Average < Good."""
    pairs = [(a, h) for a, h in pairs if a in ORDER and h in ORDER]
    n, k = len(pairs), 3
    if n == 0:
        return None
    obs = [[0] * k for _ in range(k)]
    for a, h in pairs:
        obs[ORDER[a]][ORDER[h]] += 1
    rows = [sum(obs[i]) for i in range(k)]
    cols = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    w = lambda i, j: (i - j) ** 2 / (k - 1) ** 2
    num = sum(w(i, j) * obs[i][j] for i in range(k) for j in range(k))
    den = sum(w(i, j) * rows[i] * cols[j] / n for i in range(k) for j in range(k))
    return None if den == 0 else round(1 - num / den, 3)


def calibration_report(prompt_version: Optional[str] = None, include_reference_calls: bool = False) -> dict:
    pairs = db.ai_vs_human(prompt_version)
    if not include_reference_calls:
        # Reference calls are shown to the AI as examples, so they would flatter the numbers.
        pairs = [(e, h) for e, h in pairs if not h["use_as_reference"]]

    per_criterion, disagreements, totals = [], [], []
    for c in config.CRITERIA:
        rows = []
        for ev, human in pairs:
            if c.key not in human["scores"] or not ev.get("result"):
                continue
            ai_item = next((x for x in ev["result"]["criteria"] if x["key"] == c.key), None)
            if ai_item is None:
                continue
            ai, hu = float(ai_item["score"]), float(human["scores"][c.key])
            rows.append((ai, hu))
            if ai != hu:
                disagreements.append({
                    "recording_id": ev["recording_id"], "agent_name": ev["agent_name"], "criterion": c.name,
                    "ai": score_label(ai), "human": score_label(hu), "ai_reason": ai_item["reason"],
                    "human_comment": human.get("comment") or human.get("areas_of_improvement"),
                    "evaluation_id": ev["id"],
                })
        n = len(rows)
        per_criterion.append({
            "key": c.key, "name": c.name, "calls": n,
            "exact_agreement": round(sum(a == h for a, h in rows) / n, 3) if n else None,
            "within_half_point": round(sum(abs(a - h) <= 0.5 for a, h in rows) / n, 3) if n else None,
            "ai_stricter": sum(a < h for a, h in rows),
            "ai_more_lenient": sum(a > h for a, h in rows),
            "weighted_kappa": _weighted_kappa(rows),
        })

    for ev, human in pairs:
        if ev.get("result") and all(c.key in human["scores"] for c in config.CRITERIA):
            human_total = sum(float(human["scores"][c.key]) for c in config.CRITERIA)
            totals.append(ev["result"]["total_score"] - human_total)

    common = Counter((d["criterion"], d["ai"], d["human"]) for d in disagreements).most_common(10)
    return {
        "prompt_version": prompt_version or "latest evaluation of each recording",
        "calls_compared": len(pairs),
        "targets": {"exact_agreement": 0.8, "weighted_kappa": 0.6},
        "total_score": {
            "mean_absolute_error": round(sum(abs(t) for t in totals) / len(totals), 2) if totals else None,
            "mean_bias_ai_minus_human": round(sum(totals) / len(totals), 2) if totals else None,
            "within_1_point": round(sum(abs(t) <= 1 for t in totals) / len(totals), 3) if totals else None,
        },
        "criteria": per_criterion,
        "most_common_disagreements": [{"criterion": k[0], "ai": k[1], "human": k[2], "count": n} for k, n in common],
        "disagreements": disagreements,
        "prompt_versions": db.prompt_versions(),
    }


# ---------------------------------------------------------------------------
# Final scores (human review overrides AI where present)
# ---------------------------------------------------------------------------


def _latest_per_recording(evals: list[dict]) -> list[dict]:
    """Newest first from the DB; keep only the newest evaluation of each recording."""
    seen, out = set(), []
    for e in evals:
        rid = e.get("recording_id")
        if rid and rid in seen:
            continue
        if rid:
            seen.add(rid)
        out.append(e)
    return out


def final_rows(**filters) -> list[dict]:
    """One row per recording with final scores: the QA evaluator's where reviewed, else the AI's."""
    evals, _ = db.list_evaluations(limit=100_000, include_result=True, status="completed", **filters)
    evals = _latest_per_recording(evals)
    reviews = db.reviews_by_recording([e["recording_id"] for e in evals if e["recording_id"]])
    rows = []
    for e in evals:
        result = e["result"]
        ai_scores = {c["key"]: c["score"] for c in result["criteria"]}
        human = reviews.get(e["recording_id"]) if e["recording_id"] else None
        scores = {**ai_scores, **(human["scores"] if human else {})}
        rows.append({
            "evaluation": e, "result": result, "human": human, "ai_scores": ai_scores, "scores": scores,
            "total": sum(float(v) for v in scores.values()),
        })
    return rows


def agent_report(**filters) -> list[dict]:
    by_agent: dict[str, list[dict]] = defaultdict(list)
    for row in final_rows(**filters):
        e = row["evaluation"]
        agent = e["agent_name"] or row["result"].get("agent_name") or "Unknown"
        by_agent[(agent, e["agent_id"])].append(row)

    report = []
    for (agent, agent_id), rows in by_agent.items():
        n = len(rows)
        report.append({
            "agent_name": agent, "agent_id": agent_id, "calls": n,
            "average_score": round(sum(r["total"] for r in rows) / n, 2),
            "max_score": config.MAX_SCORE,
            "human_reviewed": sum(1 for r in rows if r["human"]),
            "needs_review": sum(1 for r in rows if r["result"]["needs_review"] and not r["human"]),
            "criteria": [
                {"key": c.key, "name": c.name,
                 "average": round(sum(float(r["scores"][c.key]) for r in rows) / n, 2),
                 "good": sum(1 for r in rows if float(r["scores"][c.key]) == config.SCORES["Good"]),
                 "average_count": sum(1 for r in rows if float(r["scores"][c.key]) == config.SCORES["Average"]),
                 "bad": sum(1 for r in rows if float(r["scores"][c.key]) == config.SCORES["Bad"])}
                for c in config.CRITERIA
            ],
        })
    report.sort(key=lambda a: a["average_score"], reverse=True)
    return report


# ---------------------------------------------------------------------------
# Excel export in GoZayaan's QC sheet layout
# ---------------------------------------------------------------------------

HEADER_FILL = PatternFill("solid", start_color="0B3D5C")
HEADER_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")
FILLS = {1.0: PatternFill("solid", start_color="C6EFCE"), 0.5: PatternFill("solid", start_color="FFEB9C"),
         0.0: PatternFill("solid", start_color="FFC7CE")}


def _write(ws, row: int, col: int, value: Any):
    cell = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"  # model text must never run as a formula
    cell.alignment = WRAP
    return cell


def _sheet(ws, headers: list[str], widths: list[int]):
    for col, (text, width) in enumerate(zip(headers, widths), start=1):
        cell = _write(ws, 1, col, text)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "C2"


def export_xlsx(**filters) -> bytes:
    rows = final_rows(**filters)
    wb = Workbook()

    ws = wb.active
    ws.title = "QC Sheet"
    headers = ["Date", "Recording ID", "Agent", "QC by", *[c.name for c in config.CRITERIA], "Total Score",
               "Remarks", "Areas Of Improvements", "Call Type", "Needs Review", "Review Reasons", "Call Summary", "Evaluation ID"]
    _sheet(ws, headers, [12, 14, 26, 18, *[14] * len(config.CRITERIA), 10, 20, 50, 24, 10, 50, 60, 18])
    for r, row in enumerate(rows, start=2):
        e, res, human = row["evaluation"], row["result"], row["human"]
        agent = " - ".join(x for x in [e["agent_name"] or res.get("agent_name"), e["agent_id"]] if x)
        values = [
            e["call_date"], e["recording_id"], agent, f"AI, reviewed by {human['evaluator']}" if human else "AI",
            *[score_label(row["scores"][c.key]) for c in config.CRITERIA], row["total"],
            (human or {}).get("remarks") or res.get("booking_reference"),
            (human or {}).get("areas_of_improvement") or res["areas_of_improvement"],
            (human or {}).get("call_type") or res["call_type"],
            "No" if human else ("Yes" if res["needs_review"] else "No"),
            "" if human else "\n".join(res["review_reasons"]), res["call_summary"], e["id"],
        ]
        for col, value in enumerate(values, start=1):
            cell = _write(ws, r, col, value)
            if 5 <= col < 5 + len(config.CRITERIA):
                cell.fill = FILLS.get(float(row["scores"][config.CRITERIA[col - 5].key]), PatternFill())

    ev_ws = wb.create_sheet("Evidence")
    _sheet(ev_ws, ["Recording ID", "Agent", "Criterion", "AI Score", "Final Score", "Reason", "Evidence (quotes)",
                   "Knowledge Base Evidence", "Improvement"],
           [14, 24, 26, 12, 12, 70, 70, 60, 50])
    r = 2
    for row in rows:
        e, res = row["evaluation"], row["result"]
        for item in res["criteria"]:
            quotes = "\n".join(f"[{q['t']}] {q['speaker']}: {q['quote']}" + ("" if q["verified"] else "  (not found in transcript)")
                               for q in item["evidence"])
            values = [e["recording_id"], e["agent_name"] or res.get("agent_name"), item["name"], score_label(item["score"]),
                      score_label(row["scores"][item["key"]]), item["reason"], quotes,
                      "\n".join(f"[{q['section_id']}] {q['quote']}" + ("" if q["verified"] else "  (not found in knowledge base)")
                                for q in item.get("kb_evidence") or []), item.get("improvement")]
            for col, value in enumerate(values, start=1):
                _write(ev_ws, r, col, value)
            r += 1

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
