"""
Calibration: measure how closely the AI matches GoZayaan's human QA, then improve it.

    # 1. Import the human QC sheet, run the AI on the matching recordings, print agreement:
    python calibrate.py --sheet "useful-docs/gozayan sample qc.xlsx" --audio-dir useful-docs

    # 2. Read the disagreements, add rulings to knowledge/calibration_rulings.md (or fix rubric.yaml /
    #    knowledge/policies.md), then re-score the same calls with the new rules and compare:
    python calibrate.py --sheet "useful-docs/gozayan sample qc.xlsx" --audio-dir useful-docs

    # Report only (no new AI runs), optionally for one prompt version:
    python calibrate.py --report-only [--prompt-version abc123]

The sheet is GoZayaan's own format: Date, Recording ID, Agent, QC by, the 10 criteria
("1 (Good)" / "0.5 (Average)" / "0 (Bad)"), Total Score, Remarks, Areas Of Improvements, Call Type.
Recordings are matched to sheet rows by the recording ID in the file name (e.g. "imran id-612865.mp3").
Each run creates new evaluations, so earlier prompt versions stay comparable.
"""
import argparse
import asyncio
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook

import config
import db
import reports
import worker
from reviews import save_review

RATING_WORDS = {"good": 1.0, "average": 0.5, "avg": 0.5, "bad": 0.0}


def _norm(text) -> str:
    """First line of a header, letters and digits only. A header broken over two lines ("Areas Of
    \nImprovements") keeps both lines when the first one is too short to name the column."""
    lines = [l for l in str(text or "").split("\n") if l.strip()] or [""]
    first = re.sub(r"[^a-z0-9]", "", lines[0].lower())
    return first + re.sub(r"[^a-z0-9]", "", lines[1].lower()) if first == "areasof" and len(lines) > 1 else first


def _parse_score(value) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower()
    m = re.match(r"^\s*([01](?:\.5)?|0?\.5)", text)
    if m:
        return float(m.group(1))
    for word, points in RATING_WORDS.items():
        if word in text:
            return points
    return None


def _split_agent(text: str) -> tuple[Optional[str], Optional[str]]:
    """'Amena Khatun Jumur- 110' -> ('Amena Khatun Jumur', '110')."""
    text = (text or "").strip()
    m = re.match(r"^(.*?)[\s\-–]+(\d+)$", text)
    return (m.group(1).strip(" -"), m.group(2)) if m else (text or None, None)


def read_sheet(path: str) -> list[dict]:
    ws = load_workbook(path, data_only=True).active
    rows = list(ws.iter_rows(values_only=True))
    # Headers may span two rows (GoZayaan's sheet puts the criteria in row 2 under a merged cell).
    header_rows = 2 if rows and len(rows) > 1 and any(_norm(v).startswith("greeting") for v in rows[1]) else 1
    width = max(len(r) for r in rows[:header_rows])
    headers = []
    for i in range(width):
        values = [rows[r][i] if i < len(rows[r]) else None for r in range(header_rows)]
        headers.append(next((v for v in reversed(values) if v), None))

    col = {}
    for i, h in enumerate(headers):
        n = _norm(h)
        for c in config.CRITERIA:
            if n and (n.startswith(_norm(c.name)) or n.startswith(_norm(c.key))):
                col[c.key] = i
        for field, label in [("date", "date"), ("recording_id", "recordingid"), ("agent", "agent"), ("qc_by", "qcby"),
                             ("remarks", "remarks"), ("areas", "areasofimprovements"), ("call_type", "calltype")]:
            if n == label or (field == "areas" and n.startswith("areasofimprovement")):
                col.setdefault(field, i)
    missing = [c.name for c in config.CRITERIA if c.key not in col]
    if missing or "recording_id" not in col:
        sys.exit(f"Could not find these columns in the sheet: {missing + ([] if 'recording_id' in col else ['Recording ID'])}")

    out = []
    for r in rows[header_rows:]:
        get = lambda f: r[col[f]] if f in col and col[f] < len(r) else None
        if get("recording_id") is None:
            continue
        scores = {c.key: _parse_score(get(c.key)) for c in config.CRITERIA}
        if any(v is None for v in scores.values()):
            print(f"  skipped {get('recording_id')}: not every criterion is scored")
            continue
        d = get("date")
        name, agent_id = _split_agent(str(get("agent") or ""))
        out.append({
            "recording_id": str(get("recording_id")).strip().removesuffix(".0"),
            "call_date": d.date().isoformat() if isinstance(d, datetime) else (d.isoformat() if isinstance(d, date) else None),
            "agent_name": name, "agent_id": agent_id, "evaluator": str(get("qc_by") or "QA"),
            "scores": scores, "remarks": get("remarks"), "areas": get("areas"), "call_type": get("call_type"),
        })
    return out


def find_recordings(audio_dir: str) -> dict[str, Path]:
    found = {}
    for p in Path(audio_dir).iterdir():
        if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg"):
            runs = re.findall(r"\d{5,}", p.stem)
            if runs:
                found[max(runs, key=len)] = p
    return found


async def run_ai(sheet_rows: list[dict], recordings: dict[str, Path]) -> list[str]:
    ids = []
    for row in sheet_rows:
        path = recordings.get(row["recording_id"])
        if not path:
            print(f"  no recording found for {row['recording_id']}")
            continue
        eval_id = db.create_evaluation(row["recording_id"], row["agent_name"], row["agent_id"], row["call_date"], path.name)
        stored = config.RECORDINGS_DIR / f"{eval_id}{path.suffix.lower()}"
        shutil.copyfile(path, stored)
        db.update_evaluation(eval_id, audio_path=str(stored))
        ids.append(eval_id)
    print(f"Scoring {len(ids)} recording(s) with the AI...")
    await asyncio.gather(*(worker.submit(i) for i in ids))
    for i in ids:
        e = db.get_evaluation(i)
        status = f"{e['result']['total_score']:g}/{config.MAX_SCORE:g}" if e["status"] == "completed" else f"FAILED: {e['error']}"
        print(f"  {e['recording_id']}: {status}")
    return ids


def print_report(report: dict, sheet_rows: list[dict]) -> None:
    print(f"\nPrompt version: {report['prompt_version']}   Calls compared: {report['calls_compared']}")
    if not report["calls_compared"]:
        return
    print(f"\n{'Criterion':<28}{'n':>4}{'Exact':>8}{'±0.5':>7}{'Kappa':>8}{'AI stricter':>13}{'AI lenient':>12}")
    print("-" * 80)
    for c in report["criteria"]:
        if not c["calls"]:
            continue
        kappa = "-" if c["weighted_kappa"] is None else c["weighted_kappa"]
        flag = "  <- below target" if c["exact_agreement"] < report["targets"]["exact_agreement"] else ""
        print(f"{c['name'][:27]:<28}{c['calls']:>4}{c['exact_agreement']:>8.0%}{c['within_half_point']:>7.0%}{kappa:>8}"
              f"{c['ai_stricter']:>13}{c['ai_more_lenient']:>12}{flag}")
    t = report["total_score"]
    if t["mean_absolute_error"] is not None:
        print(f"\nTotal score: mean absolute error {t['mean_absolute_error']} points, bias (AI - human) {t['mean_bias_ai_minus_human']:+}, "
              f"within 1 point {t['within_1_point']:.0%}")

    if sheet_rows:
        human_totals = {r["recording_id"]: sum(r["scores"].values()) for r in sheet_rows}
        print(f"\n{'Recording':<12}{'Human':>7}{'AI':>6}   Disagreements")
        by_rec = {}
        for d in report["disagreements"]:
            by_rec.setdefault(d["recording_id"], []).append(f"{d['criterion']} AI {d['ai'].split()[0]} vs QA {d['human'].split()[0]}")
        for ev, _ in db.ai_vs_human(None if report["prompt_version"].startswith("latest") else report["prompt_version"]):
            rid = ev["recording_id"]
            if rid in human_totals:
                print(f"{rid:<12}{human_totals[rid]:>7g}{ev['result']['total_score']:>6g}   {'; '.join(by_rec.get(rid, [])) or '-'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet", help="GoZayaan QC sheet (.xlsx) scored by human QA.")
    parser.add_argument("--audio-dir", help="Folder with the recordings (recording ID in the file name).")
    parser.add_argument("--report-only", action="store_true", help="Do not run the AI; just report agreement.")
    parser.add_argument("--prompt-version", help="Report on this prompt version only.")
    parser.add_argument("--json-out", help="Write the full calibration report (with every disagreement) to this file.")
    args = parser.parse_args()

    db.init_db()
    sheet_rows = []
    if args.sheet:
        sheet_rows = read_sheet(args.sheet)
        for row in sheet_rows:
            save_review(row["recording_id"], row["evaluator"], row["scores"], remarks=row["remarks"],
                        areas_of_improvement=row["areas"], call_type=row["call_type"])
        print(f"Imported {len(sheet_rows)} human-scored call(s) from {args.sheet}")

    version = args.prompt_version
    if not args.report_only:
        if not (args.sheet and args.audio_dir):
            sys.exit("--sheet and --audio-dir are needed to run the AI (or use --report-only).")
        ids = asyncio.run(run_ai(sheet_rows, find_recordings(args.audio_dir)))
        done = [db.get_evaluation(i) for i in ids]
        version = version or next((e["prompt_version"] for e in done if e["prompt_version"]), None)

    report = reports.calibration_report(version)
    print_report(report, sheet_rows)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nFull report written to {args.json_out}")


if __name__ == "__main__":
    main()
