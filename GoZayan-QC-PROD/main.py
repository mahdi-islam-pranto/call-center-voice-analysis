"""
GoZayaan Call QC API.

Run ONE process (background jobs and the SQLite database are local to it):
    uvicorn main:app --host 0.0.0.0 --port 8000

Interactive docs: http://localhost:8000/docs   Integration guide: API.md
"""
import asyncio
import hashlib
import hmac
import os
import re
from contextlib import asynccontextmanager
from datetime import date
from typing import Optional

import httpx
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Query, Request, Security, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
import db
import reports
import worker
from audio import ALLOWED_EXTENSIONS, build_upload_source
from reviews import ReviewError, save_review
from schemas import Evaluation, HumanReviewIn


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    worker.resume_unfinished()
    worker.prune_recordings()
    yield


app = FastAPI(
    title=f"{config.BRAND_NAME} Call QC API",
    version="2.0.0",
    description=(
        f"AI quality check of {config.BRAND_NAME} call recordings on the 10-criteria QC sheet. "
        "Each criterion is scored Good = 1, Average = 0.5, Bad = 0, with the reason and verbatim evidence; "
        "the total is the sum (out of 10). QA evaluators' own scores can be posted back to measure and improve the AI."
    ),
    lifespan=lifespan,
)

_default_openapi = app.openapi


def _openapi_with_file_pickers():
    """Swagger UI shows file fields (lists, optional files) as text boxes; rewrite them as binary so /docs shows file pickers."""
    if app.openapi_schema is None:
        schema = _default_openapi()
        for body in schema.get("components", {}).get("schemas", {}).values():
            for name, prop in body.get("properties", {}).items():
                items = prop.get("items", {})
                if items.get("contentMediaType") == "application/octet-stream":
                    items.pop("contentMediaType")
                    items["format"] = "binary"
                file_variant = next((v for v in prop.get("anyOf", []) if v.get("contentMediaType") == "application/octet-stream"), None)
                if file_variant:  # Optional[UploadFile]
                    body["properties"][name] = {k: v for k, v in prop.items() if k != "anyOf"} | {"type": "string", "format": "binary"}
    return app.openapi_schema


app.openapi = _openapi_with_file_pickers
app.mount("/static", StaticFiles(directory=config.BASE_DIR / "static"), name="static")

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


# The web app does not ask users for a key: opening the page sets a signed session cookie that the
# API accepts instead of X-API-Key. Other clients (wallboard, scripts) still send X-API-Key.
_WEB_COOKIE = "qc_web_session"
_WEB_TOKEN = hmac.new(",".join(sorted(config.API_KEYS)).encode(), b"gozayaan-qc-web-app", hashlib.sha256).hexdigest()


def require_api_key(key: Optional[str] = Security(_api_key_header),
                    web_session: Optional[str] = Cookie(None, alias=_WEB_COOKIE, include_in_schema=False)) -> None:
    if not config.API_KEYS or key in config.API_KEYS:
        return
    if config.WEB_APP_OPEN and web_session and hmac.compare_digest(web_session, _WEB_TOKEN):
        return
    raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key header.")


auth = [Depends(require_api_key)]

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _check_date(value: Optional[str], field: str) -> Optional[str]:
    if value and not _DATE.match(value):
        raise HTTPException(status_code=400, detail=f"{field} must be YYYY-MM-DD.")
    return value or None


def _recording_id_from_name(file_name: str) -> Optional[str]:
    """'imran id-612865.mp3' -> '612865' (longest run of 5+ digits), used when recording_id is not sent."""
    runs = re.findall(r"\d{5,}", os.path.splitext(file_name)[0])
    return max(runs, key=len) if runs else None


def _get_or_404(eval_id: str) -> dict:
    row = db.get_evaluation(eval_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    return row


# ---------------------------------------------------------------------------
# Info
# ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
async def frontend(request: Request):
    """QA evaluator web app: upload recordings, read the scored QC, download the Excel sheet."""
    response = FileResponse(config.BASE_DIR / "templates" / "index.html", headers={"Cache-Control": "no-cache"})
    if config.API_KEYS and config.WEB_APP_OPEN:
        response.set_cookie(_WEB_COOKIE, _WEB_TOKEN, max_age=30 * 24 * 3600, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/qc/criteria", dependencies=auth)
async def criteria():
    """The scorecard: 10 criteria, what each score means, call types, models in use."""
    return config.public_criteria()


# ---------------------------------------------------------------------------
# Evaluations
# ---------------------------------------------------------------------------


@app.post("/qc/evaluations", response_model=Evaluation, status_code=202, dependencies=auth)
async def create_evaluation(
    file: Optional[UploadFile] = File(None, description="Call recording (.mp3 / .wav / .m4a / .ogg). Or send audio_url."),
    audio_url: Optional[str] = Form(None, description="URL the API can download the recording from (instead of file)."),
    recording_id: Optional[str] = Form(None, description="Dialler recording ID. If blank, taken from digits in the file name."),
    agent_name: Optional[str] = Form(None),
    agent_id: Optional[str] = Form(None),
    call_date: Optional[str] = Form(None, description="YYYY-MM-DD. Defaults to today."),
    wait: bool = Form(False, description="true = wait for the result (about 30-90 s per call). false = poll GET /qc/evaluations/{id}."),
):
    """Submits one call recording for QC. Returns the evaluation (status 'queued', or 'completed' with wait=true)."""
    call_date = _check_date(call_date, "call_date") or date.today().isoformat()
    if file is not None and file.filename:
        file_name, data = file.filename, await file.read()
    elif audio_url:
        file_name = os.path.basename(audio_url.split("?")[0]) or "recording.mp3"
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                resp = await client.get(audio_url)
                resp.raise_for_status()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not download audio_url: {str(e)[:200]}")
        data = resp.content
        if not os.path.splitext(file_name)[1].lower() in ALLOWED_EXTENSIONS:
            file_name += ".mp3"
    else:
        raise HTTPException(status_code=400, detail="Send a recording file or an audio_url.")

    try:
        eval_id, task = _queue(file_name, data, recording_id, agent_name, agent_id, call_date)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if wait:
        await task
    return db.get_evaluation(eval_id)


def _queue(file_name: str, data: bytes, recording_id: Optional[str], agent_name: Optional[str],
           agent_id: Optional[str], call_date: str):
    """Validates one recording, stores it and queues it. Raises ValueError if the file is not usable."""
    audio = build_upload_source(file_name, data)
    recording_id = (recording_id or "").strip() or _recording_id_from_name(audio.file_name)
    eval_id = db.create_evaluation(recording_id, (agent_name or "").strip() or None, (agent_id or "").strip() or None,
                                   call_date, audio.file_name)
    path = config.RECORDINGS_DIR / f"{eval_id}{os.path.splitext(audio.file_name)[1].lower()}"
    path.write_bytes(audio.data)
    db.update_evaluation(eval_id, audio_path=str(path))
    return eval_id, worker.submit(eval_id)


class BatchCreated(BaseModel):
    queued: list[Evaluation]
    failed: dict[str, str]


def _nth(values: list[str], i: int) -> Optional[str]:
    """Per-file value; a single value applies to every file."""
    values = [v for v in values or [] if v is not None]
    if len(values) == 1:
        return values[0]
    return values[i] if i < len(values) else None


@app.post("/qc/evaluations/batch", response_model=BatchCreated, status_code=202, dependencies=auth)
async def create_batch(
    files: list[UploadFile] = File(..., description="Several call recordings (.mp3 / .wav / .m4a / .ogg)."),
    recording_ids: list[str] = Form([], description="One per file, same order. Blank = taken from the file name."),
    agent_names: list[str] = Form([], description="One per file, same order - or a single value for all files."),
    agent_ids: list[str] = Form([], description="One per file, same order - or a single value for all files."),
    call_dates: list[str] = Form([], description="YYYY-MM-DD, one per file or a single value for all. Default today."),
    wait: bool = Form(False, description="true = wait until every file is scored (can take several minutes)."),
):
    """Submits several recordings at once. Each becomes its own evaluation; poll each id with
    GET /qc/evaluations/{id}. Files that cannot be used are listed in `failed`; the rest are still queued."""
    files = [f for f in files if f.filename]
    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one recording.")
    if len(files) > config.MAX_BATCH_FILES:
        raise HTTPException(status_code=400, detail=f"At most {config.MAX_BATCH_FILES} recordings per batch.")

    ids, tasks, failed = [], [], {}
    for i, f in enumerate(files):
        call_date = _nth(call_dates, i)
        if call_date and not _DATE.match(call_date):
            failed[f.filename] = "call_date must be YYYY-MM-DD."
            continue
        try:
            eval_id, task = _queue(f.filename, await f.read(), _nth(recording_ids, i), _nth(agent_names, i),
                                   _nth(agent_ids, i), call_date or date.today().isoformat())
        except ValueError as e:
            failed[f.filename] = str(e)
            continue
        ids.append(eval_id)
        tasks.append(task)

    if wait and tasks:
        await asyncio.gather(*tasks)
    return {"queued": [db.get_evaluation(i) for i in ids], "failed": failed}


@app.get("/qc/evaluations/{eval_id}", response_model=Evaluation, dependencies=auth)
async def get_evaluation(eval_id: str):
    """Status and, when completed, the full result: scores, reasons, evidence, transcript."""
    return _get_or_404(eval_id)


class EvaluationList(BaseModel):
    total: int
    items: list[Evaluation]


@app.get("/qc/evaluations", response_model=EvaluationList, dependencies=auth)
async def list_evaluations(
    recording_id: Optional[str] = None,
    agent: Optional[str] = Query(None, description="Agent name (partial match) or agent ID."),
    date_from: Optional[str] = Query(None, description="Call date from, YYYY-MM-DD."),
    date_to: Optional[str] = Query(None, description="Call date to, YYYY-MM-DD."),
    status: Optional[str] = Query(None, pattern="^(queued|processing|completed|failed)$"),
    needs_review: Optional[bool] = None,
    include_result: bool = Query(False, description="Include full results (larger response)."),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Lists evaluations, newest first."""
    items, total = db.list_evaluations(
        limit=limit, offset=offset, include_result=include_result, recording_id=recording_id, agent=agent,
        date_from=_check_date(date_from, "date_from"), date_to=_check_date(date_to, "date_to"),
        status=status, needs_review=needs_review,
    )
    return {"total": total, "items": items}


@app.get("/qc/evaluations/{eval_id}/audio", dependencies=auth)
async def get_evaluation_audio(eval_id: str):
    """The stored call recording, for playback next to the transcript."""
    _get_or_404(eval_id)
    audio_path = db.get_audio_path(eval_id)
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=404, detail="The recording file for this evaluation is no longer stored.")
    ext = os.path.splitext(audio_path)[1].lower()
    return FileResponse(audio_path, media_type=ALLOWED_EXTENSIONS.get(ext, "application/octet-stream"))


@app.post("/qc/evaluations/{eval_id}/rerun", response_model=Evaluation, status_code=202, dependencies=auth)
async def rerun_evaluation(eval_id: str, wait: bool = Query(False)):
    """Scores the same recording again with the current rules (after the knowledge base or rubric improved).
    Creates a new evaluation; the old one is kept for comparison."""
    old = _get_or_404(eval_id)
    audio_path = db.get_audio_path(eval_id)
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=409, detail="The recording file for this evaluation is no longer stored.")
    os.utime(audio_path)  # counts as recent again, so the recording retention keeps it
    new_id = db.create_evaluation(old["recording_id"], old["agent_name"], old["agent_id"], old["call_date"], old["file_name"])
    db.update_evaluation(new_id, audio_path=audio_path)
    task = worker.submit(new_id)
    if wait:
        await task
    return db.get_evaluation(new_id)


# ---------------------------------------------------------------------------
# Human QA reviews (feedback that improves the AI)
# ---------------------------------------------------------------------------


@app.put("/qc/reviews/{recording_id}", dependencies=auth)
async def put_review(recording_id: str, body: HumanReviewIn):
    """Saves the QA evaluator's scores for a recording. Send only the criteria they changed;
    the rest are taken from the AI evaluation. Calling it again replaces the review."""
    try:
        return save_review(recording_id, **body.model_dump())
    except ReviewError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/qc/reviews/{recording_id}", dependencies=auth)
async def get_review(recording_id: str):
    review = db.get_review(recording_id)
    if review is None:
        raise HTTPException(status_code=404, detail="No QA review for this recording.")
    return review


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@app.get("/qc/reports/agents", dependencies=auth)
async def agents_report(
    date_from: Optional[str] = None, date_to: Optional[str] = None, agent: Optional[str] = None,
):
    """Per-agent average score and per-criterion averages. Uses the QA evaluator's scores where a
    call was reviewed, otherwise the AI's; one (latest) evaluation per recording."""
    return reports.agent_report(date_from=_check_date(date_from, "date_from"), date_to=_check_date(date_to, "date_to"), agent=agent)


@app.get("/qc/reports/calibration", dependencies=auth)
async def calibration_report(
    prompt_version: Optional[str] = Query(None, description="Only AI evaluations made with this prompt version."),
    include_reference_calls: bool = Query(False, description="Reference calls are examples the AI has seen; excluded by default."),
):
    """How closely the AI agrees with GoZayaan QA, per criterion, plus every disagreement."""
    return reports.calibration_report(prompt_version, include_reference_calls)


@app.get("/qc/usage", dependencies=auth)
async def usage_report(
    date_from: Optional[str] = Query(None, description="Processed on or after, YYYY-MM-DD."),
    date_to: Optional[str] = Query(None, description="Processed on or before, YYYY-MM-DD."),
    group_by: str = Query("day", pattern="^(day|month)$"),
):
    """Gemini tokens and cost (USD) spent, per day or month, with totals and average per call.
    Cost is only calculated when the QC_*_PRICE_* settings are filled in .env."""
    return db.usage_summary(_check_date(date_from, "date_from"), _check_date(date_to, "date_to"), group_by)


@app.get("/qc/export.xlsx", dependencies=auth)
async def export_xlsx(
    date_from: Optional[str] = None, date_to: Optional[str] = None, agent: Optional[str] = None,
    ids: Optional[str] = Query(None, description="Comma-separated evaluation IDs: export only these calls."),
):
    """QC sheet in GoZayaan's column layout (final scores) plus an Evidence sheet."""
    id_list = [i.strip() for i in (ids or "").split(",") if i.strip()][:500] or None
    data = reports.export_xlsx(date_from=_check_date(date_from, "date_from"), date_to=_check_date(date_to, "date_to"),
                               agent=agent, ids=id_list)
    if id_list:
        name = f"gozayaan_qc_{len(id_list)}_calls_{date.today().isoformat()}.xlsx"
    else:
        name = f"gozayaan_qc_{date_from or 'all'}_{date_to or 'all'}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
