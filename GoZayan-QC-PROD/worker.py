"""
Background processing of evaluations.

Each submitted recording is saved to data/recordings/ and processed in the background
(at most QC_MAX_CONCURRENCY calls at a time). Status lives in the database, so a
restart picks up anything that was queued or in progress. Run ONE API process.
"""
import asyncio
import logging
from typing import Optional

import config
import db
from audio import load_audio_file
from pipeline import CallMeta, evaluate_call, short_error

logger = logging.getLogger("gozayaan_qc")

_semaphore: Optional[asyncio.Semaphore] = None
_tasks: dict[str, asyncio.Task] = {}


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(config.MAX_CONCURRENT_CALLS)
    return _semaphore


async def _process(eval_id: str) -> None:
    async with _sem():
        row = db.get_evaluation(eval_id)
        audio_path = db.get_audio_path(eval_id)
        if row is None or not audio_path:
            db.update_evaluation(eval_id, status="failed", error="Recording file is missing.")
            return
        db.update_evaluation(eval_id, status="processing")
        try:
            audio = load_audio_file(audio_path, row["file_name"])
            meta = CallMeta(recording_id=row["recording_id"], agent_name=row["agent_name"],
                            agent_id=row["agent_id"], call_date=row["call_date"])
            outcome = await evaluate_call(audio, meta)
            result = outcome.result.model_dump(mode="json")
            db.update_evaluation(
                eval_id, status="completed", result=result, usage=outcome.usage, models=outcome.models,
                prompt_version=outcome.prompt_version, total_score=outcome.result.total_score,
                needs_review=int(outcome.result.needs_review), error=None,
                agent_name=row["agent_name"] or outcome.result.agent_name,
            )
        except Exception as e:
            logger.exception("Evaluation %s failed", eval_id)
            db.update_evaluation(eval_id, status="failed", error=short_error(e))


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
