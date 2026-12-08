# GoZayaan Call QC API: Integration Guide

**For:** the backend team adding AI call QC to the GoZayaan wallboard / call-center software.
**API version:** 2.0.0

You send us a call recording. About 30-90 seconds later, the API returns that call scored on GoZayaan's
**10-criteria QC sheet**. Each criterion is scored **Good = 1, Average = 0.5 or Bad = 0** and comes with a
reason, timestamped quotes from the call, and a tip for the agent. The total score is out of 10.

---

## Contents

1. [Getting started (the handover)](#1-getting-started-the-handover)
2. [Quick start: your first call in 5 minutes](#2-quick-start-your-first-call-in-5-minutes)
3. [How the integration works](#3-how-the-integration-works)
4. [Authentication and security](#4-authentication-and-security)
5. [Endpoint reference](#5-endpoint-reference)
6. [The result object](#6-the-result-object)
7. [The 10 criteria](#7-the-10-criteria)
8. [Errors and troubleshooting](#9-errors-and-troubleshooting)
9. [Limits and important notes](#10-limits-and-important-notes)
10. [Go-live checklist](#11-go-live-checklist)

---

## 1. Getting started (the handover)

### What you get from us

| Item                       | Example                          | Notes                                                                                                                 |
| -------------------------- | -------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Base URL**         | `http://138.252.115.100:6043/` | Every path in this guide is relative to it                                                                            |
| **API key**          | `gzqc_xxxxxxxxxxxxxxxx`        | Shared privately, never by email or chat in plain text. Ask us for a separate key per environment (test / production) |
| **Interactive docs** | `<BASE_URL>/docs`              | Swagger UI: try every endpoint in the browser, see every field                                                        |
| **Contact**          | the QC API owner                 | For new keys, errors you can't explain, or scoring questions                                                          |

### What we need from you

- The **server IP / environment** that will call the API, if we restrict access by IP.
- How your dialler exposes recordings: as **files** you can upload, or as **URLs** our server can download.
- The **recording ID, agent name, agent ID and call date** for each call. These show up in reports and the Excel export.

### Integration steps

| Step | What you do                                                                                  | Done when                               |
| ---- | -------------------------------------------------------------------------------------------- | --------------------------------------- |
| 1    | Open `<BASE_URL>/health`                                                                   | It returns `{"status":"ok"}`          |
| 2    | Open `<BASE_URL>/docs`, click **Authorize**, enter the key, run `GET /qc/criteria` | You see the 10 criteria                 |
| 3    | Submit one real recording ([quick start](#2-quick-start-your-first-call-in-5-minutes))        | You get a `completed` result          |
| 4    | Build submit + poll in your backend ([section 3](#3-how-the-integration-works))               | New calls get scored automatically      |
| 5    | Show the result in your UI ([section 6](#6-the-result-object))                                | Agents / QA can see scores and evidence |
| 6    | Add the QA review form (`PUT /qc/reviews/...`)                                             | QA evaluators can correct scores        |
| 7    | Add reports / Excel download if needed                                                       | Wallboard shows agent averages          |
| 8    | Go through the [go-live checklist](#11-go-live-checklist)                                     | Ready for production                    |

Steps 1-5 are the minimum. Step 6 is strongly recommended, because QA corrections are how the AI improves.

---

## 2. Quick start: your first call in 5 minutes

Replace `BASE_URL` and `KEY` with what you were given.

**1. Check the server is up** (no key needed):

```bash
curl BASE_URL/health
# {"status":"ok"}
```

**2. Submit a recording:**

```bash
curl -X POST BASE_URL/qc/evaluations \
  -H "X-API-Key: KEY" \
  -F "file=@613425.mp3" \
  -F "recording_id=613425" \
  -F "agent_name=Amena Khatun Jumur" \
  -F "agent_id=110" \
  -F "call_date=2025-11-01"
```

Response (`202 Accepted`):

```json
{ "id": "3086ed49bb344285", "status": "queued", "recording_id": "613425", "result": null, ... }
```

**3. Poll until it's done** (every 10-15 seconds):

```bash
curl -H "X-API-Key: KEY" BASE_URL/qc/evaluations/3086ed49bb344285
```

When `status` is `"completed"`, the `result` field holds the scores. That's the whole integration loop.

> **Tip:** for testing you can add `-F "wait=true"` so the request waits and returns the finished result
> directly. Don't use `wait=true` in production: requests take 30-90 seconds and proxies may time out.

---

## 3. How the integration works

The API is **asynchronous**: you submit a recording, get an ID back straight away, and fetch the result later.

```
 Your backend                                   QC API
 ─────────────                                  ──────
 call ends, recording saved
      │
      │  POST /qc/evaluations  (file or audio_url + call info)
      ├──────────────────────────────────────────►  status: queued
      │◄──────────────────────────────────────────  { id }
      │  save id against the call
      │
      │  every 10-15 s:  GET /qc/evaluations/{id}
      ├──────────────────────────────────────────►  queued → processing → completed / failed
      │◄──────────────────────────────────────────  { status, result }
      │
      │  completed → save result, show in UI
      │  needs_review = true → put it in the QA "to check" queue
      │
      │  QA evaluator corrects a score:
      │  PUT /qc/reviews/{recording_id}
      └──────────────────────────────────────────►  stored, used to measure + improve the AI
```

### Recommended design

1. **Save the evaluation `id`** with the call in your database as soon as you submit, along with a status column.
2. **Poll from a background job**, not from the user's browser. Poll every 10-15 s, and stop after
   ~10 minutes without completion (treat that as failed and retry later).
3. **Store the final `result` JSON** on your side. You don't need to call our API every time someone opens the page.
4. On `failed`, read `error`, log it, and resubmit once if the cause was temporary.
5. Many calls at once? Use `POST /qc/evaluations/batch` (up to 50 files), or submit one by one. The server
   queues everything and processes a few calls in parallel, so you don't need your own throttling for normal volume.

### Evaluation status values

| `status`     | Meaning                                 | What to do                    |
| -------------- | --------------------------------------- | ----------------------------- |
| `queued`     | Waiting for a free slot                 | Keep polling                  |
| `processing` | Being scored now                        | Keep polling                  |
| `completed`  | Done, `result` is filled              | Save and show it              |
| `failed`     | Could not be scored, `error` says why | Log it; resubmit if temporary |

If the server restarts, queued and in-progress calls are picked up again automatically.

---

## 4. Authentication and security

Send the API key in a header on **every** request except `/health`:

```
X-API-Key: <your key>
```

A missing or wrong key returns `401 Unauthorized`.

**Security rules**

- **Call the API from your backend only.** Never put the key in browser JavaScript, a mobile app or a public repo.
- Keep the key in an environment variable or secret store (e.g. `QC_API_KEY`), not in code.
- If a key may have leaked, tell us: we issue a new one and switch the old one off.
- The audio endpoint (`/qc/evaluations/{id}/audio`) also needs the key. A browser `<audio>` tag can't send
  headers, so **proxy it through your backend** (your server fetches it with the key and streams it to the user).

---

## 5. Endpoint reference

| Method | Path                           | Purpose                                              |
| ------ | ------------------------------ | ---------------------------------------------------- |
| GET    | `/health`                    | Is the server up? (no key)                           |
| GET    | `/qc/criteria`               | The 10 criteria, score meanings, call types          |
| POST   | `/qc/evaluations`            | **Submit one recording**                       |
| POST   | `/qc/evaluations/batch`      | Submit up to 50 recordings at once                   |
| GET    | `/qc/evaluations/{id}`       | **Status and result of one evaluation**        |
| GET    | `/qc/evaluations`            | List / search evaluations                            |
| GET    | `/qc/evaluations/{id}/audio` | Download the stored recording (for playback)         |
| POST   | `/qc/evaluations/{id}/rerun` | Score the same recording again with the latest rules |
| PUT    | `/qc/reviews/{recording_id}` | **Save the QA evaluator's scores**             |
| GET    | `/qc/reviews/{recording_id}` | Read the QA evaluator's scores                       |
| GET    | `/qc/reports/agents`         | Per-agent averages (for the wallboard)               |
| GET    | `/qc/reports/calibration`    | How often the AI agrees with QA (for the QA lead)    |
| GET    | `/qc/export.xlsx`            | Download the QC sheet in GoZayaan's Excel layout     |
| GET    | `/qc/usage`                  | AI tokens and cost, per day or month                 |

The ones in **bold** are all you need for a basic integration.

### POST /qc/evaluations: submit one recording

Body: `multipart/form-data`.

| Field            | Required                            | Notes                                                                                                                                |
| ---------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `file`         | `file` **or** `audio_url` | `.mp3`, `.wav`, `.m4a` or `.ogg`, up to 20 MB                                                                                |
| `audio_url`    | `file` **or** `audio_url` | A URL **our server** can download the recording from (must be reachable from it, no login)                                     |
| `recording_id` | recommended                         | Your dialler's recording ID. If blank, the longest run of 5+ digits in the file name is used (`imran id-612865.mp3` → `612865`) |
| `agent_name`   | recommended                         | e.g. `Amena Khatun Jumur`                                                                                                          |
| `agent_id`     | recommended                         | e.g. `110`                                                                                                                         |
| `call_date`    | recommended                         | `YYYY-MM-DD`. Defaults to today                                                                                                    |
| `wait`         | no                                  | `true` = wait for the finished result in this request. Default `false`                                                           |

Response `202`: an [evaluation object](#6-the-result-object) with `status: "queued"`.

Using a URL instead of a file:

```bash
curl -X POST BASE_URL/qc/evaluations -H "X-API-Key: KEY" \
  -F "audio_url=https://dialler.example.com/rec/613425.mp3" \
  -F "recording_id=613425" -F "agent_name=Amena Khatun Jumur" -F "agent_id=110" -F "call_date=2025-11-01"
```

### POST /qc/evaluations/batch: submit several recordings

Up to 50 files per request. Each file becomes its own evaluation. Repeat a field once per file,
**in the same order as `files`**:

| Field                                          | Notes                                                                          |
| ---------------------------------------------- | ------------------------------------------------------------------------------ |
| `files`                                      | Repeat once per recording                                                      |
| `recording_ids`                              | One per file. If left out, each ID is read from its file name                  |
| `agent_names`, `agent_ids`, `call_dates` | One per file, **or a single value that applies to every file**           |
| `wait`                                       | `true` waits until all files are scored (several minutes). Default `false` |

```bash
curl -X POST BASE_URL/qc/evaluations/batch -H "X-API-Key: KEY" \
  -F "files=@612865.mp3" -F "files=@613606.mp3" \
  -F "recording_ids=612865" -F "recording_ids=613606" \
  -F "agent_names=Imran Hossan" -F "agent_ids=111" -F "call_dates=2025-11-01"
```

Response `202`:

```json
{
  "queued": [ { "id": "a1b2...", "status": "queued", ... }, { "id": "c3d4...", ... } ],
  "failed": { "notes.txt": "only .mp3, .wav … are supported" }
}
```

Bad files are listed in `failed`; the rest are still queued. Poll each `queued[].id`.

### GET /qc/evaluations/: status and result

Returns the [evaluation object](#6-the-result-object). `result` is `null` until `status` is `completed`.
Returns `404` if the id doesn't exist.

### GET /qc/evaluations: list and search

| Query parameter            | Notes                                                                    |
| -------------------------- | ------------------------------------------------------------------------ |
| `recording_id`           | Exact recording ID                                                       |
| `agent`                  | Agent name (partial match) or agent ID                                   |
| `date_from`, `date_to` | Call date range, `YYYY-MM-DD`                                          |
| `status`                 | `queued`, `processing`, `completed` or `failed`                  |
| `needs_review`           | `true` = only calls the AI wants a QA evaluator to check               |
| `include_result`         | `true` = include the full results (larger response). Default `false` |
| `limit`, `offset`      | Paging. `limit` default 50, max 500                                    |

Newest first. Response: `{ "total": 123, "items": [ <evaluation>, … ] }`.

```bash
curl -H "X-API-Key: KEY" "BASE_URL/qc/evaluations?agent=110&date_from=2025-11-01&needs_review=true"
```

### GET /qc/evaluations//audio: play the recording

Returns the audio file. `404` if the file is no longer stored (see [limits](#10-limits-and-important-notes)).
Proxy it through your backend; see [security](#4-authentication-and-security).

### POST /qc/evaluations//rerun: score again

Scores the same recording again with the current rules (for example after the knowledge base was updated).
Creates a **new** evaluation with a new `id`; the old one is kept. Optional query `?wait=true`.
Returns `409` if the recording file is no longer stored.

### PUT /qc/reviews/: save the QA evaluator's scores

When a QA evaluator confirms or corrects the AI's scores, send them here. Body: JSON.

```json
{
  "evaluator": "Tanha",
  "scores": { "language_proficiency": 0, "qa_satisfaction": 0.5 },
  "areas_of_improvement": "Pronunciation: air astra (not ear astra), transfer",
  "comment": "Mispronounced airline name - QA counts this as Bad",
  "use_as_reference": false
}
```

| Field                    | Required    | Notes                                                                                                                                                         |
| ------------------------ | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `evaluator`            | yes         | QA evaluator's name                                                                                                                                           |
| `scores`               | yes         | `{ criterion_key: 1 \| 0.5 \| 0 }`. **Send only the criteria they changed**; the rest are copied from the AI. Send `{}` if they agree with everything |
| `comment`              | recommended | **Why** they disagree. This text is what improves the AI                                                                                                |
| `areas_of_improvement` | no          | Their version of the "Areas Of Improvements" column                                                                                                           |
| `remarks`              | no          | The "Remarks" column (e.g. booking ID)                                                                                                                        |
| `call_type`            | no          | Correct call type if the AI got it wrong (see `GET /qc/criteria`)                                                                                           |
| `evaluation_id`        | no          | Which AI evaluation was reviewed. Defaults to the latest one for this recording                                                                               |
| `use_as_reference`     | no          | `true` adds this call to the examples the AI learns GoZayaan's scoring style from. **QA lead only**, on clear, typical calls                          |

- Criterion keys must come from `GET /qc/criteria` (see [section 7](#7-the-10-criteria)), otherwise `400`.
- Calling it again for the same recording **replaces** the earlier review.
- The response contains the full review, including all 10 final scores and `total_score`.

### GET /qc/reviews/

Returns the saved review, or `404` if there is none. Note: `GET /qc/evaluations/{id}` always returns
the **AI's** scores. To show the final score in your UI, use the review's scores where a review exists.

### GET /qc/reports/agents: wallboard averages

Query: `date_from`, `date_to`, `agent`. Per agent: number of calls, average total score, per-criterion
averages and Good/Average/Bad counts, how many calls were human-reviewed, and how many still wait for
review. Where a call was reviewed, the QA evaluator's score is used; only the latest evaluation per recording counts.

### GET /qc/reports/calibration: AI vs QA agreement

For the QA lead. Per criterion: how often the AI agreed with QA, plus a list of every disagreement.
Query: `prompt_version` (only evaluations made with that version of the rules), `include_reference_calls` (default `false`).

### GET /qc/export.xlsx: Excel download

Query: `date_from`, `date_to`, `agent`, or `ids` (comma-separated evaluation IDs, to export just those calls).
Returns an `.xlsx` file:

- **QC Sheet**: GoZayaan's QC sheet columns (Date, Recording ID, Agent, QC by, the 10 criteria, Total Score,
  Remarks, Areas Of Improvements, Call Type), plus Needs Review and Call Summary. Uses final scores
  (QA's where reviewed).
- **Evidence**: one row per call and criterion, with the reason and quotes.

```bash
curl -H "X-API-Key: KEY" -o qc_nov.xlsx "BASE_URL/qc/export.xlsx?date_from=2025-11-01&date_to=2025-11-30"
```

### GET /qc/usage: AI cost

Query: `date_from`, `date_to` (processing date), `group_by` (`day` or `month`). Returns totals
(evaluations, tokens, `cost_usd`, average per call) and one row per period. Failed evaluations are counted
too, because the AI provider bills for the work done before the failure. `cost_usd` is only filled in
when prices are configured on the server; `unpriced_evaluations` counts the ones without a cost.

---

## 6. The result object

Every evaluation endpoint returns this shape:

```json
{
  "id": "3086ed49bb344285",
  "status": "completed",
  "recording_id": "613425",
  "agent_name": "Amena Khatun Jumur",
  "agent_id": "110",
  "call_date": "2025-11-01",
  "file_name": "613425.mp3",
  "created_at": "2025-11-01T10:02:11",
  "completed_at": "2025-11-01T10:03:20",
  "error": null,
  "prompt_version": "a91c…",
  "models": { … },
  "usage": { … },
  "result": { … }
}
```

When `status` is `completed`, `result` looks like this (shortened):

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
  "knowledge_base_sections": [ { "id": "F.4", "title": "Flight Services - How can I cancel my flight?" } ],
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
  "voice": { "energy": "normal", "pace": "appropriate", "tone": "…", "accent": "…",
             "pronunciation_check": [ … ], "filler_phrases": [ … ] }
}
```

### Field guide

| Field                                                  | What it is                                                                                                | How to show it                                       |
| ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| `total_score` / `max_score`                        | Sum of the 10 scores, out of 10                                                                           | Big number on the call card                          |
| `criteria[]`                                         | Always all 10 criteria, in QC sheet order                                                                 | One row per criterion                                |
| `criteria[].key`                                     | Stable ID (e.g. `greeting`)                                                                             | Use this in your code and DB                         |
| `criteria[].name`                                    | QC sheet column header                                                                                    | Use this as the label                                |
| `criteria[].score` / `rating`                      | `1`/`0.5`/`0` and `Good`/`Average`/`Bad`                                                      | Green / amber / red badge                            |
| `criteria[].reason`                                  | Why this score, with timestamps                                                                           | Under the badge                                      |
| `criteria[].faults`                                  | What went wrong, with timestamps                                                                          | Bullet list                                          |
| `criteria[].evidence[]`                              | Quotes from the call (`t` = MM:SS)                                                                      | Clickable quote that seeks the audio player to `t` |
| `evidence[].verified`                                | `false` = quote not found in the transcript                                                             | Show with a warning or grey it out                   |
| `criteria[].kb_evidence[]`                           | Knowledge base text the agent was compared with (only Product/Service Knowledge and Solution Explanation) | Next to the agent's quote                            |
| `criteria[].improvement`                             | What the agent should do instead (`null` if Good)                                                       | Coaching tip                                         |
| `criteria[].confidence`                              | `high` / `medium` / `low`                                                                           | Optional; low = worth a QA look                      |
| `needs_review` + `review_reasons`                  | The AI is unsure and wants a QA evaluator to check                                                        | Feed a "To check" queue                              |
| `areas_of_improvement`                               | 1-3 key coaching points                                                                                   | Summary box                                          |
| `call_summary`, `call_type`, `booking_reference` | What the call was about                                                                                   | Call header                                          |
| `transcript[]`                                       | Full call, turn by turn (`t`, `speaker`, `text`)                                                    | Transcript panel, synced with audio                  |
| `events[]`                                           | Holds, dead air, interruptions, escalations…                                                             | Timeline markers                                     |
| `voice`                                              | Energy, pace, tone, pronunciation checks, filler phrases                                                  | Optional detail tab                                  |
| `knowledge_base_sections`                            | Which knowledge base sections the AI checked                                                              | Optional detail                                      |
| `prompt_version`                                     | Which version of the scoring rules was used                                                               | Store it; useful when comparing scores over time     |

---

## 7. The 10 criteria

| #  | `key`                      | Name (QC sheet column)    |
| -- | ---------------------------- | ------------------------- |
| 1  | `greeting`                 | Greeting Opening/Ending   |
| 2  | `active_listening`         | Active Listening          |
| 3  | `product_knowledge`        | Product/Service Knowledge |
| 4  | `solution_explanation`     | Solution Explanation      |
| 5  | `no_assistance`            | No Assistance             |
| 6  | `politeness_empathy`       | Politeness and Empathy    |
| 7  | `language_proficiency`     | Language Proficiency      |
| 8  | `first_contact_resolution` | First Contact Resolution  |
| 9  | `escalation`               | Escalation                |
| 10 | `qa_satisfaction`          | QA Satisfaction           |

Scores: **Good = 1, Average = 0.5, Bad = 0**. Max total = 10.

`GET /qc/criteria` returns the same list with what Good/Average/Bad mean for each one, plus the list of
call types. Read the list from that endpoint (e.g. at startup) instead of hard-coding it, so a change on
our side doesn't need a change on yours.

---


## 8. Errors and troubleshooting

Every error returns JSON with a `detail` message: `{ "detail": "call_date must be YYYY-MM-DD." }`.

| Code | Meaning              | Common causes                                                                                                                               |
| ---- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| 400  | Bad input            | Wrong file type, file over 20 MB, no file or `audio_url`, `audio_url` not downloadable, bad date format, invalid score or criterion key |
| 401  | Not authorised       | Missing `X-API-Key` header, typo in the key, or an old key                                                                                |
| 404  | Not found            | Wrong evaluation ID, no review for that recording, or the audio file was already removed                                                    |
| 409  | Can't re-run         | The recording file is no longer stored on the server                                                                                        |
| 422  | Request format wrong | Sent JSON where `multipart/form-data` is expected (or the reverse), or a missing required field                                           |
| 5xx  | Server problem       | Retry after a short wait; contact us if it continues                                                                                        |

| Problem                              | Check                                                                                                         |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| Always `401`                       | Header name is exactly `X-API-Key`; no spaces or quotes around the key                                      |
| `audio_url` gives `400`          | Can **our** server open that URL without a login or VPN? Try it with `curl` from outside your network |
| Status stays `queued` a long time  | Many calls were submitted together; they're processed a few at a time. Keep polling                           |
| `failed` with an AI/provider error | Usually temporary. Resubmit the recording once                                                                |
| Scores differ after `/rerun`       | Expected: scores can move a little between runs, and change when the rules are updated (`prompt_version`)   |

---

## 9. Limits and important notes

| Limit                         | Value                                  |
| ----------------------------- | -------------------------------------- |
| File types                    | `.mp3`, `.wav`, `.m4a`, `.ogg` |
| Max file size                 | 20 MB                                  |
| Max files per batch           | 50                                     |
| Max `limit` when listing    | 500                                    |
| Time per call                 | ~30-90 seconds                         |
| Recordings kept on the server | Only the newest 20 (configurable)      |

- **Keep your own copy of recordings.** The server keeps only the newest recordings. Older evaluations
  keep their scores, transcript and evidence, but their audio returns `404` and `/rerun` returns `409`.
- **One evaluation per call.** Don't resubmit the same call to score it again; use `/rerun` (the old result is kept).
- **The AI is a first pass, not the final word.** Scores can move slightly between runs and improve as QA
  feedback is added. Calls with `needs_review: true` should be checked by a QA evaluator.
- **Final score = QA's score where a review exists**, otherwise the AI's. Reports and the Excel export already do this.

---

## 11. Go-live checklist

- [ ] API key stored as a secret on the backend, not in frontend code or git
- [ ] Separate keys for test and production
- [ ] Submit runs automatically when a call recording is ready, with `recording_id`, `agent_name`, `agent_id`, `call_date`
- [ ] Evaluation `id` saved with the call
- [ ] Polling runs in a background job, with a timeout and handling for `failed`
- [ ] Final `result` stored on your side
- [ ] UI shows total score, 10 criteria with reason and evidence, and areas of improvement
- [ ] `needs_review` calls appear in a QA "to check" list
- [ ] QA evaluators can save corrections with `PUT /qc/reviews/{recording_id}`, including a comment
- [ ] Audio playback goes through your backend (the key is never sent to the browser)
- [ ] Errors are logged with the `detail` message
- [ ] Tested end to end with at least 5 real calls
