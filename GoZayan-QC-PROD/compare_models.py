"""
Model comparison: score the same human-QC'd calls with several model setups and see which one
comes closest to GoZayaan's human QA, and at what cost per call.

    python compare_models.py --sheet "useful-docs/gozayan sample qc.xlsx" --audio-dir useful-docs \
        --scorer gemini:gemini-3.5-flash:audio:medium \
        --scorer gemini:gemini-3.5-flash:text:medium \
        --scorer openai:gpt-6-luna:text:medium \
        --scorer openrouter:qwen/qwen3.8-omni-flash:audio \
        --scorer openrouter:qwen/qwen3.8-omni-flash:text

    # Also compare listeners (each listener is combined with every scorer):
    ... --listener gemini:gemini-3.1-flash-lite:low --listener openrouter:qwen/qwen3.8-omni-flash

A setup is  provider:model[:audio|text][:thinking level]  - provider gemini | openrouter | openai;
audio/text = whether the scoring pass gets the recording (openai is text only). With no --listener,
the .env listening model is used; with no --scorer, the .env scoring model.

The listening pass runs ONCE per call per listener and its notes are saved, so every scorer judges
exactly the same notes: differences come from the scorer only. --repeats N scores each call N times
(the models are not deterministic; with few calls, one run is noisy).
Nothing is written to the QC database. Results go to data/model_comparison/<time>/: report.md (the
summary), results.json (every rating and reason) and notes/ (the listening notes, reused with --notes-from).
"""
import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import config
from audio import AudioSource, load_audio_file
from calibrate import find_recordings, read_sheet
from pipeline import CallMeta, build_result, run_listening, run_scoring, short_error, summarize_usage
from prompts import build_kb_message, build_listening_prompt, build_scoring_prompt, prompt_version
from schemas import ListeningNotes

# USD per 1M tokens: input, audio input, output. Used when the provider does not report the cost
# (OpenRouter does, and its figure is used instead). Check them against the providers' pricing pages.
PRICES = {
    "gemini-3.1-flash-lite": (0.25, 0.50, 1.50),
    "gemini-3.5-flash-lite": (0.30, 0.30, 2.50),
    "gemini-3.5-flash": (1.50, 1.50, 9.00),
    "gemini-3.8-flash": (1.50, 1.50, 7.50),  # standard price from 1 Jan 2027 (introductory $0.75 / $3.75 until then)
    "gpt-6-luna": (0.10, 0.10, 0.50),
    "gpt-5.6-luna": (0.20, 0.20, 1.20),
    "qwen/qwen3.8-omni-flash": (0.15, 0.15, 0.47),
}
THINKING = {"none", "minimal", "low", "medium", "high", "xhigh"}


def parse_spec(text: str, listening: bool = False) -> config.ModelSpec:
    parts = text.split(":")
    provider, rest = parts[0].strip().lower(), parts[1:]
    thinking, audio = "", True
    while rest and rest[-1].lower() in THINKING | {"audio", "text"}:
        token = rest.pop().lower()
        if token in ("audio", "text"):
            audio = token == "audio"
        else:
            thinking = token
    model = ":".join(rest)
    if not model:
        sys.exit(f"'{text}': expected provider:model[:audio|text][:thinking]")
    errors = (config.model_setup_errors(provider, "gemini", False) if listening
              else config.model_setup_errors("gemini", provider, audio))
    if errors:
        sys.exit(f"'{text}': {' '.join(errors)}")
    if listening and not audio:
        sys.exit(f"'{text}': the listening pass always gets the audio.")
    return config.ModelSpec(provider, model, thinking, audio)


def _slug(spec: config.ModelSpec) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", f"{spec.provider}-{spec.model}-{spec.thinking}".lower()).strip("-")


def _cost(usage: dict, pass_name: str, model: str) -> Optional[float]:
    """Cost of one pass: the provider's own figure, else tokens x PRICES."""
    b = (usage.get("passes") or {}).get(pass_name)
    if not b:
        return None
    if b.get("cost_usd") is not None:
        return b["cost_usd"]
    price = PRICES.get(model)
    if not price:
        return None
    text = b["input_tokens"] - b["audio_input_tokens"]
    return (text * price[0] + b["audio_input_tokens"] * price[1] + b["output_tokens"] * price[2]) / 1_000_000


async def listen(sem, listener: config.ModelSpec, rec_id: str, audio: AudioSource, notes_dir: Path, reuse_dir: Optional[Path],
                 any_prompt: bool = False):
    """Listening notes for one call (reused from --notes-from when the same listener and prompt made them)."""
    prompt = build_listening_prompt()
    name = f"{_slug(listener)}/{rec_id}.json"
    if reuse_dir and (reuse_dir / name).exists():
        saved = json.loads((reuse_dir / name).read_text(encoding="utf-8"))
        if any_prompt or saved.get("listening_prompt_version") == prompt_version(prompt, "", listener, listener):
            (notes_dir / name).parent.mkdir(parents=True, exist_ok=True)
            (notes_dir / name).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
            return ListeningNotes(**saved["notes"]), saved["usage"], saved["seconds"]
        print(f"  {rec_id}: saved notes were made with another listening prompt - listening again")
    usage: dict = {}
    async with sem:
        start = time.monotonic()
        try:
            notes = await run_listening(audio, prompt, usage, listener)
        except Exception as e:  # one more try: a network error / timeout should not drop the call
            print(f"  {rec_id}: listening failed ({short_error(e)}), trying once more")
            notes = await run_listening(audio, prompt, usage, listener)
        seconds = round(time.monotonic() - start, 1)
    summary = summarize_usage(usage, audio.duration_seconds)
    (notes_dir / name).parent.mkdir(parents=True, exist_ok=True)
    (notes_dir / name).write_text(json.dumps({
        "listener": listener.label(), "listening_prompt_version": prompt_version(prompt, "", listener, listener),
        "notes": notes.model_dump(mode="json"), "usage": summary, "seconds": seconds,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return notes, summary, seconds


async def score(sem, scorer: config.ModelSpec, rec_id: str, audio: AudioSource, notes: ListeningNotes) -> dict:
    prompt = build_scoring_prompt(scorer.audio)
    kb_message, kb_sections, _ = build_kb_message(notes.kb_sections, notes.scenario_ids)
    usage: dict = {}
    async with sem:
        start = time.monotonic()
        out, error = None, None
        for _ in range(2):  # one more try after a network error / timeout / unreadable reply
            try:
                out = await run_scoring(audio, notes, prompt, kb_message, usage, scorer)
                break
            except Exception as e:
                error = short_error(e)
        if out is None:
            return {"error": error, "usage": summarize_usage(usage, audio.duration_seconds) if usage else None}
        seconds = round(time.monotonic() - start, 1)
    result = build_result(CallMeta(recording_id=rec_id), audio, notes, out, kb_sections)
    return {"result": result.model_dump(mode="json"), "usage": summarize_usage(usage, audio.duration_seconds),
            "seconds": seconds}


def summarise(runs: list[dict], human: dict[str, dict]) -> dict:
    keys = [c.key for c in config.CRITERIA]
    ok = [r for r in runs if "result" in r]
    errors, biases, cells, per_crit = [], [], [], {k: [] for k in keys}
    lenient = stricter = 0
    for r in ok:
        h = human[r["recording_id"]]
        ai_total, h_total = r["result"]["total_score"], sum(h.values())
        errors.append(abs(ai_total - h_total))
        biases.append(ai_total - h_total)
        for c in r["result"]["criteria"]:
            same = c["score"] == h[c["key"]]
            cells.append(same)
            per_crit[c["key"]].append(same)
            lenient += c["score"] > h[c["key"]]
            stricter += c["score"] < h[c["key"]]
    mean = lambda xs: round(statistics.mean(xs), 3) if xs else None
    return {
        "runs": len(runs), "failed": len(runs) - len(ok),
        "cell_agreement": mean(cells), "mae": mean(errors), "bias": mean(biases),
        "within_1": mean([e <= 1 for e in errors]),
        "ai_mean_total": mean([r["result"]["total_score"] for r in ok]),
        "ai_more_lenient_cells": lenient, "ai_stricter_cells": stricter,
        "per_criterion": {k: mean(v) for k, v in per_crit.items()},
        "listening_cost": mean([r["listening_cost"] for r in ok if r.get("listening_cost") is not None]),
        "scoring_cost": mean([r["scoring_cost"] for r in ok if r.get("scoring_cost") is not None]),
        "scoring_seconds": mean([r["seconds"] for r in ok]),
        "scoring_input_tokens": mean([r["usage"]["passes"]["scoring"]["input_tokens"] for r in ok]),
        "scoring_output_tokens": mean([r["usage"]["passes"]["scoring"]["output_tokens"] for r in ok]),
    }


def write_report(out_dir: Path, setups: list[dict], human: dict[str, dict], sheet: str) -> str:
    names = {c.key: c.name for c in config.CRITERIA}
    money = lambda v: "-" if v is None else f"${v:.4f}"
    lines = [f"# Model comparison - {datetime.now():%Y-%m-%d %H:%M}", "",
             f"{len(human)} human-scored calls from `{sheet}` (human mean total "
             f"{statistics.mean(sum(h.values()) for h in human.values()):.2f}/{config.MAX_SCORE:g}). "
             "Every scorer judged the same listening notes. Lower MAE and bias near 0 = closer to the human QA.", "",
             "| Listener | Scorer | Runs (failed) | Total MAE | Bias (AI-human) | Within 1 pt | Criteria agreement "
             "| AI mean | Listening $/call | Scoring $/call | Total $/call | Scoring s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in setups:
        m = s["summary"]
        total = None if m["listening_cost"] is None or m["scoring_cost"] is None else m["listening_cost"] + m["scoring_cost"]
        lines.append(f"| {s['listener']} | {s['scorer']} | {m['runs']} ({m['failed']}) | {m['mae']} | "
                     f"{'-' if m['bias'] is None else f'{m['bias']:+.2f}'} | "
                     f"{'-' if m['within_1'] is None else f'{m['within_1']:.0%}'} | "
                     f"{'-' if m['cell_agreement'] is None else f'{m['cell_agreement']:.0%}'} | {m['ai_mean_total']} | "
                     f"{money(m['listening_cost'])} | {money(m['scoring_cost'])} | {money(total)} | {m['scoring_seconds']} |")
    lines += ["", "## Agreement with the human QA per criterion", "",
              "| Criterion | " + " | ".join(f"{s['scorer']}" + (f" / {s['listener']}" if len({x['listener'] for x in setups}) > 1 else "")
                                           for s in setups) + " |",
              "|---|" + "---|" * len(setups)]
    for key, name in names.items():
        cells = [s["summary"]["per_criterion"].get(key) for s in setups]
        lines.append(f"| {name} | " + " | ".join("-" if v is None else f"{v:.0%}" for v in cells) + " |")
    lines += ["", "## Total score per call (human vs each setup; several numbers = repeats)", "",
              "| Recording | Human | " + " | ".join(s["scorer"] for s in setups) + " |",
              "|---|---|" + "---|" * len(setups)]
    for rec_id, h in human.items():
        row = [rec_id, f"{sum(h.values()):g}"]
        for s in setups:
            vals = [f"{r['result']['total_score']:g}" if "result" in r else "fail" for r in s["runs"] if r["recording_id"] == rec_id]
            row.append(", ".join(vals) or "-")
        lines.append("| " + " | ".join(row) + " |")
    lines += ["", "Costs: OpenRouter's billed cost where it reports one, else tokens x the prices in compare_models.py "
              "(estimates - check them). Details of every rating: results.json."]
    text = "\n".join(lines) + "\n"
    (out_dir / "report.md").write_text(text, encoding="utf-8")
    return text


async def main_async(args) -> None:
    listeners = [parse_spec(s, listening=True) for s in args.listener] or [config.LISTENING]
    scorers = [parse_spec(s) for s in args.scorer] or [config.SCORING]
    human = {r["recording_id"]: r["scores"] for r in read_sheet(args.sheet)}
    recordings = find_recordings(args.audio_dir)
    missing = [rid for rid in human if rid not in recordings]
    for rid in missing:
        print(f"  no recording for {rid} - skipped")
        human.pop(rid)
    if args.recordings:
        human = {rid: h for rid, h in human.items() if rid in set(args.recordings)}
    if args.limit:
        human = dict(list(human.items())[:args.limit])
    if not human:
        sys.exit("No human-scored call has a recording.")
    audios = {rid: load_audio_file(str(recordings[rid])) for rid in human}
    out_dir = Path(args.out or config.DATA_DIR / "model_comparison" / f"{datetime.now():%Y%m%d-%H%M%S}")
    (out_dir / "notes").mkdir(parents=True, exist_ok=True)
    reuse = Path(args.notes_from) / "notes" if args.notes_from else None
    sem = asyncio.Semaphore(config.MAX_CONCURRENT_CALLS)
    print(f"{len(human)} call(s) x {len(listeners)} listener(s) x {len(scorers)} scorer(s) x {args.repeats} repeat(s) -> {out_dir}")

    setups = []
    for listener in listeners:
        print(f"\nListening with {listener.label()} ...")
        heard = await asyncio.gather(*(listen(sem, listener, rid, audios[rid], out_dir / "notes", reuse, args.reuse_any_notes) for rid in human),
                                     return_exceptions=True)
        notes = {}
        for rid, h in zip(human, heard):
            if isinstance(h, Exception):
                print(f"  {rid}: listening FAILED - {short_error(h)}")
            else:
                notes[rid] = h
        jobs = [(scorer, rid) for scorer in scorers for rid in notes for _ in range(args.repeats)]
        print(f"Scoring {len(jobs)} run(s) ...")
        results = await asyncio.gather(*(score(sem, scorer, rid, audios[rid], notes[rid][0]) for scorer, rid in jobs))
        for scorer in scorers:
            runs = []
            for (sc, rid), r in zip(jobs, results):
                if sc is scorer:
                    r.update(recording_id=rid, listening_cost=_cost(notes[rid][1], "listening", listener.model),
                             scoring_cost=_cost(r.get("usage") or {}, "scoring", scorer.model))
                    runs.append(r)
                    if "error" in r:
                        print(f"  {scorer.label()} / {rid}: FAILED - {r['error']}")
            setups.append({"listener": listener.label(), "scorer": scorer.label(), "runs": runs,
                           "summary": summarise(runs, human)})

    (out_dir / "results.json").write_text(json.dumps({"human": human, "setups": setups}, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    print("\n" + write_report(out_dir, setups, human, args.sheet))
    print(f"Written to {out_dir}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet", required=True, help="GoZayaan QC sheet (.xlsx) scored by human QA.")
    parser.add_argument("--audio-dir", required=True, help="Folder with the recordings (recording ID in the file name).")
    parser.add_argument("--listener", action="append", default=[], help="Listening setup (repeatable). Default: .env.")
    parser.add_argument("--scorer", action="append", default=[], help="Scoring setup (repeatable). Default: .env.")
    parser.add_argument("--repeats", type=int, default=1, help="Score each call this many times per scorer.")
    parser.add_argument("--limit", type=int, default=0, help="Only the first N calls of the sheet (a quick check).")
    parser.add_argument("--recordings", nargs="+", help="Only these recording IDs.")
    parser.add_argument("--notes-from", help="An earlier output folder: reuse its listening notes instead of listening again.")
    parser.add_argument("--reuse-any-notes", action="store_true",
                        help="With --notes-from: reuse the notes even if the listening prompt has changed since "
                             "(to test scoring changes only).")
    parser.add_argument("--out", help="Output folder (default data/model_comparison/<time>).")
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
