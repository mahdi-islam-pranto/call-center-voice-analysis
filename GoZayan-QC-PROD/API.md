# GoZayaan Call QC API: integration guide

The API scores a call recording on GoZayaan's 10-criteria QC sheet. Each criterion gets
**Good = 1, Average = 0.5 or Bad = 0**, with a reason and quotes from the call as evidence.
The total score is the sum, out of 10.

Interactive docs (try every endpoint in the browser): `http://<host>:8000/docs`

## Authentication

Send the key you were given in every request:

```
X-API-Key: <your key>
```

A missing or wrong key returns `401`. `GET /health` needs no key.

## Typical flow

1. **Submit** a recording: `POST /qc/evaluations` returns an `id` with `status: "queued"`.
2. **Poll** `GET /qc/evaluations/{id}` every 10-15 s until `status` is `completed` or `failed`.
   A call takes about 30-90 seconds.
3. **Show** the result: the 10 scores, total, reasons, evidence and areas of improvement.
   Highlight calls with `needs_review: true`; the AI wants a QA evaluator to check them.
4. **Send the QA evaluator's scores back** with `PUT /qc/reviews/{recording_id}` when they
   confirm or change a score. This is how the AI gets measured and improved.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check (no key needed) |
| GET | `/qc/criteria` | The 10 criteria, score meanings, call types |
| POST | `/qc/evaluations` | Submit one recording |
| POST | `/qc/evaluations/batch` | Submit several recordings at once |
| GET | `/qc/evaluations/{id}` | Status and result of one evaluation |
| GET | `/qc/evaluations` | List / filter evaluations |
| POST | `/qc/evaluations/{id}/rerun` | Score the same recording again with the latest rules |
| PUT | `/qc/reviews/{recording_id}` | Save the QA evaluator's scores |
| GET | `/qc/reviews/{recording_id}` | Read the QA evaluator's scores |
| GET | `/qc/reports/agents` | Per-agent averages (for the wallboard) |
| GET | `/qc/reports/calibration` | AI vs QA agreement (for the QA lead) |
| GET | `/qc/export.xlsx` | QC sheet in GoZayaan's Excel layout |
| GET | `/qc/usage` | Gemini tokens and cost spent, per day or month |

### POST /qc/evaluations

`multipart/form-data`:

| Field | Required | Notes |
|---|---|---|
| `file` | one of file / audio_url | `.mp3`, `.wav`, `.m4a` or `.ogg`, up to 20 MB |
| `audio_url` | one of file / audio_url | A URL the API server can download the recording from |
| `recording_id` | recommended | Dialler recording ID. If blank, the longest run of 5+ digits in the file name is used |
| `agent_name` | recommended | e.g. `Amena Khatun Jumur` |
| `agent_id` | recommended | e.g. `110` |
| `call_date` | recommended | `YYYY-MM-DD`. Defaults to today |
| `wait` | no | `true` holds the request open until the result is ready. Default `false` |

```bash
curl -X POST http://host:8000/qc/evaluations \
  -H "X-API-Key: KEY" \
  -F "file=@613425.mp3" -F "recording_id=613425" \
  -F "agent_name=Amena Khatun Jumur" -F "agent_id=110" -F "call_date=2025-11-01"
```

Response `202`:

```json
{ "id": "3086ed49bb344285", "status": "queued", "recording_id": "613425", ... "result": null }
```

### POST /qc/evaluations/batch

Several recordings in one request (up to 50; set with `QC_MAX_BATCH_FILES`). Each file becomes its
own evaluation. `multipart/form-data`; repeat a field once per file, in the same order as `files`:

| Field | Notes |
|---|---|
| `files` | Repeat once per recording |
| `recording_ids` | One per file. If left out, each ID is read from its file name |
| `agent_names`, `agent_ids`, `call_dates` | One per file, **or a single value that applies to every file** |
| `wait` | `true` waits until all files are scored (several minutes). Default `false` |

```bash
curl -X POST http://host:8000/qc/evaluations/batch -H "X-API-Key: KEY" \
  -F "files=@612865.mp3" -F "files=@613606.mp3" \
  -F "agent_names=Imran Hossan" -F "agent_ids=111" -F "call_dates=2025-11-01"
```

Response `202`: `{ "queued": [ <evaluation>, … ], "failed": { "notes.txt": "only .mp3, .wav … are supported" } }`.
Invalid files are listed in `failed`, and the rest are still queued. Poll each `queued[].id` with
`GET /qc/evaluations/{id}`.

### GET /qc/evaluations/{id}

`status` is one of `queued`, `processing`, `completed` or `failed`. If it is `failed`, `error` says why.
When it is `completed`, `result` holds the following (shortened):

```json
{
  "recording_id": "613425",
  "agent_name": "Amena Khatun Jumur",
  "agent_id": "110",
  "call_date": "2025-11-01",
  "qc_by": "AI",
  "total_score": 8.0,
  "max_score": 10.0,
  "criteria": [
    {
      "key": "solution_explanation",
      "name": "Solution Explanation",
      "score": 0,
      "rating": "Bad",
      "reason": "At 03:34 the agent told the customer the refund starts once they reply to the quotation email, but never gave the refundable amount. F.4: the team sends a breakdown of charges first.",
      "faults": ["03:34 - said the refund will be initiated on reply although no refundable amount was shared"],
      "evidence": [
        { "t": "03:34", "speaker": "Agent", "quote": "ইয়েস, আই কনফার্ম বা ইয়েস আই এগ্রি লিখে", "verified": true }
      ],
      "kb_evidence": [
        { "section_id": "F.4", "section_title": "Flight Services - How can I cancel my flight?",
          "quote": "After submitting a cancellation request, our team will send a detailed breakdown of any applicable charges to your registered email address.",
          "verified": true }
      ],
      "improvement": "Tell the customer the team will cross-check with the airline and share the refundable amount in a quotation before cancelling.",
      "confidence": "high"
    }
  ],
  "knowledge_base_sections": [ { "id": "F.4", "title": "Flight Services - How can I cancel my flight?" }, … ],
  "booking_reference": "FB-MQ2611240751",
  "call_type": "Child/Infant Add",
  "areas_of_improvement": "Search the flight to give an approximate infant fare.",
  "call_summary": "…",
  "call_direction": "inbound",
  "duration_seconds": 271.0,
  "needs_review": true,
  "review_reasons": ["…why a QA evaluator should check this call…"],
  "transcript": [ { "t": "00:03", "speaker": "Agent", "text": "…" } ],
  "events": [ { "t": "01:55", "type": "hold", "duration_seconds": 97, "detail": "…" } ],
  "voice": { "energy": "normal", "pace": "appropriate", "pronunciation_check": [ … ], "filler_phrases": [ … ] }
}
```

How to use the fields:
- `criteria` always holds the 10 criteria, in QC sheet order. Use `key` as the stable id; `name` is the sheet column header.
- `evidence[].verified = false` means the quote could not be matched to the transcript, so treat that quote with caution.
- `evidence[].t` is the position in the recording (MM:SS). The player can seek to it.
- `kb_evidence` (Product/Service Knowledge and Solution Explanation only) is the GoZayaan knowledge base
  text the score was compared against. Show it next to the agent's quote. `verified = false` means the
  text was not found in that section, and the call will also be in `needs_review`.
- `knowledge_base_sections` lists the knowledge base sections the AI checked this call against.
- `needs_review` with `review_reasons` drives a "to check" queue for QA evaluators.

### GET /qc/evaluations

Query parameters: `recording_id`, `agent` (partial name or ID), `date_from` and `date_to` (call date,
`YYYY-MM-DD`), `status`, `needs_review`, `include_result` (default `false`), `limit` (max 500) and `offset`.
Results are newest first. The response is `{ "total": 123, "items": [ … ] }`.

### PUT /qc/reviews/{recording_id}

The QA evaluator's scores for a call. Send **only the criteria they changed**; the API copies the
rest from the AI. Calling it again replaces the earlier review.

```json
{
  "evaluator": "Tanha",
  "scores": { "language_proficiency": 0, "qa_satisfaction": 0.5 },
  "areas_of_improvement": "Pronunciation: air astra (not ear astra), transfer",
  "comment": "Mispronounced airline name - QA counts this as Bad",
  "use_as_reference": false
}
```

- Scores must be `1`, `0.5` or `0`, and keys must come from `GET /qc/criteria`.
- `comment` should say **why** the evaluator disagrees. This text is what improves the AI.
- `use_as_reference: true` adds the call to the examples the AI learns GoZayaan's scoring style
  from. Only the QA lead should use it, on clear, typical calls.

### GET /qc/reports/agents

Query parameters: `date_from`, `date_to`, `agent`. For each agent it returns the number of calls, the average score,
per-criterion averages and Good/Average/Bad counts, how many calls are human-reviewed, and how many
are still waiting for review. Where a call was reviewed, the QA evaluator's score is used.

### GET /qc/export.xlsx

Query parameters: `date_from`, `date_to`, `agent`. It downloads an Excel file:
- **QC Sheet** has the same columns as GoZayaan's QC sheet (Date, Recording ID, Agent, QC by, the 10 criteria,
  Total Score, Remarks, Areas Of Improvements, Call Type), plus Needs Review and Call Summary.
- **Evidence** has one row per call and criterion, with the reason and quotes.

### GET /qc/usage

Query parameters: `date_from`, `date_to` (processing date, YYYY-MM-DD), `group_by` (`day` or `month`).
Returns `total` (evaluations, input/output/total tokens, `cost_usd`, average per completed call) and one row
per period. Failed evaluations are included, because Gemini bills the requests made before the failure.
Each evaluation's own `usage` field has the per-pass breakdown (listening / scoring: model, tokens,
reasoning tokens, estimated audio tokens, cost). `cost_usd` is only calculated when the `QC_*_PRICE_*`
settings are set; `unpriced_evaluations` counts the ones without a cost.

## Errors

| Code | Meaning |
|---|---|
| 400 | Bad input (wrong file type, bad date, invalid score), with `detail` saying why |
| 401 | Missing or invalid `X-API-Key` |
| 404 | Evaluation or review not found |
| 409 | Re-run is impossible because the recording file is no longer stored |

## Notes

- Only the newest `QC_MAX_STORED_RECORDINGS` (default 20) recording files are kept on the server.
  Older evaluations keep their scores and transcript, but their audio can no longer be played or re-run (404 / 409).
- Use one evaluation per call. To score a call again, use `/rerun`. The old evaluation is kept.
- Scores may change slightly when a call is re-run, and they improve as GoZayaan QA feedback is added.
  `prompt_version` on each evaluation shows which version of the rules produced it.
