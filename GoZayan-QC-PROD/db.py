"""
SQLite storage (standard library, one file at data/qc.db).

evaluations    one row per AI evaluation of a recording. Re-scoring a recording after the
               rules improve creates a NEW row, so old and new prompt versions can be compared.
human_reviews  one row per recording: the GoZayaan QA evaluator's own scores. Keyed by
               recording_id (not evaluation id) because the human score belongs to the call,
               and is compared with every AI version that scores the same call.
"""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator, Optional

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluations (
    id              TEXT PRIMARY KEY,
    status          TEXT NOT NULL,
    recording_id    TEXT,
    agent_name      TEXT,
    agent_id        TEXT,
    call_date       TEXT,
    file_name       TEXT,
    audio_path      TEXT,
    created_at      TEXT NOT NULL,
    completed_at    TEXT,
    error           TEXT,
    prompt_version  TEXT,
    models_json     TEXT,
    usage_json      TEXT,
    total_score     REAL,
    needs_review    INTEGER,
    result_json     TEXT,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    total_tokens    INTEGER,
    cost_usd        REAL
);
CREATE INDEX IF NOT EXISTS ix_eval_recording ON evaluations(recording_id);
CREATE INDEX IF NOT EXISTS ix_eval_date ON evaluations(call_date);
CREATE INDEX IF NOT EXISTS ix_eval_agent ON evaluations(agent_name);
CREATE INDEX IF NOT EXISTS ix_eval_created ON evaluations(created_at);

CREATE TABLE IF NOT EXISTS human_reviews (
    recording_id          TEXT PRIMARY KEY,
    evaluation_id         TEXT,
    evaluator             TEXT,
    scores_json           TEXT NOT NULL,
    total_score           REAL,
    remarks               TEXT,
    areas_of_improvement  TEXT,
    call_type             TEXT,
    comment               TEXT,
    use_as_reference      INTEGER DEFAULT 0,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        _migrate(conn)
        conn.executescript(SCHEMA)


_USAGE_COLUMNS = {"input_tokens": "INTEGER", "output_tokens": "INTEGER", "total_tokens": "INTEGER", "cost_usd": "REAL"}


def _migrate(conn: sqlite3.Connection) -> None:
    """Adds the token/cost columns to a database created before they existed, filled from usage_json."""
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(evaluations)")}
    if not existing:
        return  # new database: SCHEMA creates everything
    added = [c for c in _USAGE_COLUMNS if c not in existing]
    for column in added:
        conn.execute(f"ALTER TABLE evaluations ADD COLUMN {column} {_USAGE_COLUMNS[column]}")
    if added:
        rows = conn.execute("SELECT id, usage_json FROM evaluations WHERE usage_json IS NOT NULL").fetchall()
        for row in rows:
            conn.execute("UPDATE evaluations SET input_tokens = ?, output_tokens = ?, total_tokens = ?, cost_usd = ? "
                         "WHERE id = ?", (*_usage_columns(json.loads(row["usage_json"])).values(), row["id"]))


def _usage_columns(usage: Optional[dict]) -> dict:
    usage = usage or {}
    return {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "total_tokens": usage.get("total_tokens"), "cost_usd": usage.get("cost_usd")}


# ---------------------------------------------------------------------------
# Evaluations
# ---------------------------------------------------------------------------


def create_evaluation(recording_id: Optional[str], agent_name: Optional[str], agent_id: Optional[str],
                      call_date: Optional[str], file_name: Optional[str]) -> str:
    eval_id = uuid.uuid4().hex[:16]
    with connect() as conn:
        conn.execute(
            "INSERT INTO evaluations (id, status, recording_id, agent_name, agent_id, call_date, file_name, created_at) "
            "VALUES (?, 'queued', ?, ?, ?, ?, ?, ?)",
            (eval_id, recording_id, agent_name, agent_id, call_date, file_name, _now()),
        )
    return eval_id


def update_evaluation(eval_id: str, **fields: Any) -> None:
    if "usage" in fields:
        fields.update(_usage_columns(fields["usage"]))
    for key in ("models", "usage", "result"):
        if key in fields:
            value = fields.pop(key)
            fields[f"{key}_json"] = None if value is None else json.dumps(value, ensure_ascii=False)
    if fields.get("status") in ("completed", "failed"):
        fields.setdefault("completed_at", _now())
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE evaluations SET {sets} WHERE id = ?", (*fields.values(), eval_id))


def _evaluation_row(row: sqlite3.Row, include_result: bool = True) -> dict:
    data = {
        "id": row["id"], "status": row["status"], "recording_id": row["recording_id"],
        "agent_name": row["agent_name"], "agent_id": row["agent_id"], "call_date": row["call_date"],
        "file_name": row["file_name"], "created_at": row["created_at"], "completed_at": row["completed_at"],
        "error": row["error"], "prompt_version": row["prompt_version"],
        "models": json.loads(row["models_json"]) if row["models_json"] else None,
        "usage": json.loads(row["usage_json"]) if row["usage_json"] else None,
    }
    if include_result:
        data["result"] = json.loads(row["result_json"]) if row["result_json"] else None
    return data


def get_evaluation(eval_id: str) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM evaluations WHERE id = ?", (eval_id,)).fetchone()
    return _evaluation_row(row) if row else None


def get_audio_path(eval_id: str) -> Optional[str]:
    with connect() as conn:
        row = conn.execute("SELECT audio_path FROM evaluations WHERE id = ?", (eval_id,)).fetchone()
    return row["audio_path"] if row else None


def latest_evaluation_id(recording_id: str) -> Optional[str]:
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM evaluations WHERE recording_id = ? AND status = 'completed' ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (recording_id,),
        ).fetchone()
    return row["id"] if row else None


def _filters(recording_id=None, agent=None, date_from=None, date_to=None, status=None, needs_review=None,
             prompt_version=None, ids=None) -> tuple[str, list]:
    where, args = [], []
    if ids:
        where.append(f"id IN ({','.join('?' * len(ids))})"); args += list(ids)
    if recording_id:
        where.append("recording_id = ?"); args.append(recording_id)
    if agent:
        where.append("(agent_name LIKE ? OR agent_id = ?)"); args += [f"%{agent}%", agent]
    if date_from:
        where.append("call_date >= ?"); args.append(date_from)
    if date_to:
        where.append("call_date <= ?"); args.append(date_to)
    if status:
        where.append("status = ?"); args.append(status)
    if needs_review is not None:
        where.append("needs_review = ?"); args.append(int(needs_review))
    if prompt_version:
        where.append("prompt_version = ?"); args.append(prompt_version)
    return (" WHERE " + " AND ".join(where)) if where else "", args


def list_evaluations(limit: int = 50, offset: int = 0, include_result: bool = False, **filters) -> tuple[list[dict], int]:
    where, args = _filters(**filters)
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM evaluations{where}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM evaluations{where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?", (*args, limit, offset)
        ).fetchall()
    return [_evaluation_row(r, include_result) for r in rows], total


def audio_paths_in_use() -> set[str]:
    """Recordings of evaluations that are queued or processing (must not be deleted)."""
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT audio_path FROM evaluations "
                            "WHERE status IN ('queued', 'processing') AND audio_path IS NOT NULL").fetchall()
    return {r["audio_path"] for r in rows}


def usage_summary(date_from: Optional[str] = None, date_to: Optional[str] = None, group_by: str = "day") -> dict:
    """
    Gemini tokens and cost by day or month of processing (created_at, not call date). Failed evaluations
    count too: Gemini bills the requests made before the failure.
    """
    width = 7 if group_by == "month" else 10
    where, args = ["total_tokens IS NOT NULL"], []
    if date_from:
        where.append("substr(created_at, 1, 10) >= ?"); args.append(date_from)
    if date_to:
        where.append("substr(created_at, 1, 10) <= ?"); args.append(date_to)
    cols = """COUNT(*) AS evaluations,
              SUM(status = 'completed') AS completed,
              SUM(status = 'failed') AS failed,
              COALESCE(SUM(input_tokens), 0) AS input_tokens,
              COALESCE(SUM(output_tokens), 0) AS output_tokens,
              COALESCE(SUM(total_tokens), 0) AS total_tokens,
              ROUND(COALESCE(SUM(cost_usd), 0), 6) AS cost_usd,
              SUM(cost_usd IS NULL) AS unpriced_evaluations"""
    sql_where = " WHERE " + " AND ".join(where)
    with connect() as conn:
        periods = conn.execute(
            f"SELECT substr(created_at, 1, {width}) AS period, {cols} FROM evaluations{sql_where} "
            "GROUP BY period ORDER BY period DESC", args).fetchall()
        total = dict(conn.execute(f"SELECT {cols} FROM evaluations{sql_where}", args).fetchone())
    for key in ("completed", "failed", "unpriced_evaluations"):
        total[key] = total[key] or 0
    done = total["completed"]
    total["avg_tokens_per_completed_call"] = round(total["total_tokens"] / done) if done else None
    total["avg_cost_usd_per_completed_call"] = round(total["cost_usd"] / done, 6) if done else None
    return {"group_by": "month" if width == 7 else "day", "date_from": date_from, "date_to": date_to,
            "total": total, "periods": [dict(r) for r in periods]}


def unfinished_evaluations() -> list[dict]:
    """Evaluations interrupted by a restart, to be picked up again."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM evaluations WHERE status IN ('queued', 'processing') ORDER BY created_at").fetchall()
    return [{**_evaluation_row(r, False), "audio_path": r["audio_path"]} for r in rows]


# ---------------------------------------------------------------------------
# Human reviews
# ---------------------------------------------------------------------------


def upsert_review(recording_id: str, review: dict) -> None:
    now = _now()
    with connect() as conn:
        conn.execute(
            """INSERT INTO human_reviews (recording_id, evaluation_id, evaluator, scores_json, total_score, remarks,
                   areas_of_improvement, call_type, comment, use_as_reference, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(recording_id) DO UPDATE SET
                   evaluation_id = excluded.evaluation_id, evaluator = excluded.evaluator,
                   scores_json = excluded.scores_json, total_score = excluded.total_score,
                   remarks = excluded.remarks, areas_of_improvement = excluded.areas_of_improvement,
                   call_type = excluded.call_type, comment = excluded.comment,
                   use_as_reference = excluded.use_as_reference, updated_at = excluded.updated_at""",
            (recording_id, review.get("evaluation_id"), review.get("evaluator"), json.dumps(review["scores"]),
             review.get("total_score"), review.get("remarks"), review.get("areas_of_improvement"),
             review.get("call_type"), review.get("comment"), int(bool(review.get("use_as_reference"))), now, now),
        )


def _review_row(row: sqlite3.Row) -> dict:
    return {
        "recording_id": row["recording_id"], "evaluation_id": row["evaluation_id"], "evaluator": row["evaluator"],
        "scores": json.loads(row["scores_json"]), "total_score": row["total_score"], "remarks": row["remarks"],
        "areas_of_improvement": row["areas_of_improvement"], "call_type": row["call_type"], "comment": row["comment"],
        "use_as_reference": bool(row["use_as_reference"]), "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def get_review(recording_id: str) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM human_reviews WHERE recording_id = ?", (recording_id,)).fetchone()
    return _review_row(row) if row else None


def reviews_by_recording(recording_ids: list[str]) -> dict[str, dict]:
    if not recording_ids:
        return {}
    marks = ",".join("?" * len(recording_ids))
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM human_reviews WHERE recording_id IN ({marks})", recording_ids).fetchall()
    return {r["recording_id"]: _review_row(r) for r in rows}


def ai_vs_human(prompt_version: Optional[str] = None) -> list[tuple[dict, dict]]:
    """
    (latest completed AI evaluation, human review) for every reviewed recording.
    With prompt_version: only AI evaluations made with that version.
    """
    sql = """
        SELECT e.* FROM evaluations e
        JOIN human_reviews h ON h.recording_id = e.recording_id
        WHERE e.status = 'completed' {version}
          AND e.rowid = (SELECT e2.rowid FROM evaluations e2
                         WHERE e2.recording_id = e.recording_id AND e2.status = 'completed' {version2}
                         ORDER BY e2.created_at DESC, e2.rowid DESC LIMIT 1)
    """
    args: list = []
    v1 = v2 = ""
    if prompt_version:
        v1, v2 = "AND e.prompt_version = ?", "AND e2.prompt_version = ?"
        args = [prompt_version, prompt_version]
    with connect() as conn:
        rows = conn.execute(sql.format(version=v1, version2=v2), args).fetchall()
    evals = [_evaluation_row(r) for r in rows]
    reviews = reviews_by_recording([e["recording_id"] for e in evals])
    return [(e, reviews[e["recording_id"]]) for e in evals if e["recording_id"] in reviews]


def prompt_versions() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT prompt_version, COUNT(*) n, MIN(created_at) first_used, MAX(created_at) last_used FROM evaluations "
            "WHERE status = 'completed' AND prompt_version IS NOT NULL GROUP BY prompt_version ORDER BY first_used DESC"
        ).fetchall()
    return [dict(r) for r in rows]
