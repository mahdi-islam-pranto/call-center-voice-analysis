"""
Background processing of evaluations.

Each submitted recording is saved to data/recordings/ and processed in the background
(at most QC_MAX_CONCURRENCY calls at a time). Only the newest QC_MAX_STORED_RECORDINGS
files are kept there. Status lives in the database, so a
restart picks up anything that was queued or in progress. Run ONE API process.
"""
import asyncio
import logging
import os
from typing import Optional

import config
import db
from audio import load_audio_file
from pipeline import CallMeta, evaluate_call, short_error, summarize_usage

logger = logging.getLogger("gozayaan_qc")

_semaphore: Optional[asyncio.Semaphore] = None
_tasks: dict[str, asyncio.Task] = {}


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(config.MAX_CONCURRENT_CALLS)
    return _semaphore


async def _process(eval_id: str) -> None:
    try:
        async with _sem():
            await _evaluate(eval_id)
    finally:
        try:
            prune_recordings()
        except Exception:
            logger.exception("Could not prune old recordings")


async def _evaluate(eval_id: str) -> None:
    row = db.get_evaluation(eval_id)
    audio_path = db.get_audio_path(eval_id)
    if row is None or not audio_path or not os.path.exists(audio_path):
        db.update_evaluation(eval_id, status="failed", error="Recording file is missing.")
        return
    db.update_evaluation(eval_id, status="processing")
    usage: dict = {}
    audio = None
    try:
        audio = load_audio_file(audio_path, row["file_name"])
        meta = CallMeta(recording_id=row["recording_id"], agent_name=row["agent_name"],
                        agent_id=row["agent_id"], call_date=row["call_date"])
        outcome = await evaluate_call(audio, meta, usage)
        result = outcome.result.model_dump(mode="json")
        db.update_evaluation(
            eval_id, status="completed", result=result, usage=outcome.usage, models=outcome.models,
            prompt_version=outcome.prompt_version, total_score=outcome.result.total_score,
            needs_review=int(outcome.result.needs_review), error=None,
            agent_name=row["agent_name"] or outcome.result.agent_name,
        )
    except Exception as e:
        logger.exception("Evaluation %s failed", eval_id)
        # Gemini still bills the requests made before the failure, so save them.
        spent = summarize_usage(usage, audio.duration_seconds if audio else None) if usage else None
        db.update_evaluation(eval_id, status="failed", error=short_error(e), usage=spent)


def prune_recordings() -> int:
    """
    Keeps the newest QC_MAX_STORED_RECORDINGS files in data/recordings/ and deletes the rest.
    Recordings still queued or processing are never deleted. Returns how many files were deleted.
    """
    limit = config.MAX_STORED_RECORDINGS
    if limit <= 0 or not config.RECORDINGS_DIR.exists():
        return 0
    norm = lambda p: os.path.normcase(os.path.abspath(p))
    in_use = {norm(p) for p in db.audio_paths_in_use()}
    files = sorted((p for p in config.RECORDINGS_DIR.iterdir() if p.is_file()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for path in files[limit:]:
        if norm(path) in in_use:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as e:
            logger.warning("Could not delete old recording %s: %s", path, e)
    if removed:
        logger.info("Deleted %d old recording(s); keeping the newest %d.", removed, limit)
    return removed


def submit(eval_id: str) -> asyncio.Task:
    task = asyncio.create_task(_process(eval_id))
    _tasks[eval_id] = task
    task.add_done_callback(lambda _: _tasks.pop(eval_id, None))
    return task


def resume_unfinished() -> int:
    pending = db.unfinished_evaluations()
    for row in pending:
        db.update_evaluation(row["id"], status="queued")
        submit(row["id"])
    return len(pending)
