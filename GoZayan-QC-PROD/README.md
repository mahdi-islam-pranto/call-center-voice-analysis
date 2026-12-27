# GoZayaan Call QC (production API)

AI quality check of GoZayaan call recordings on GoZayaan's 10-criteria QC sheet.
Each criterion scores **Good 1 / Average 0.5 / Bad 0**, with a reason and evidence quotes from
the call. The total score is the sum (out of 10). It is an API only. The wallboard team builds
the frontend; give them [API.md](API.md).

## How a call is scored

```
recording ─► Pass 1, listening (audio model: Gemini, or Qwen omni via OpenRouter)
               timestamped transcript · holds · info asked twice · claims made without checking
               · voice energy · how key words were pronounced · filler phrases
          ─► Pass 2, scoring (pass-1 notes + knowledge/, + audio unless QC_SCORING_AUDIO=false;
               Gemini, OpenRouter, or OpenAI text-only)
               per criterion: faults found → evidence quotes → reason → rating → improvement
          ─► Code (no AI)
               quotes checked against the transcript · QA Satisfaction rule · total score
               · needs_review + reasons when something doesn't add up
```

## Files

| File | What it is | Who edits it |
|---|---|---|
| `rubric.yaml` | The 10 criteria, what Good/Average/Bad mean, call types (GoZayaan's restructured sub-categories), the QA Satisfaction rule, the fact rules applied in code after scoring, and the pronunciation watch list | You, when QA changes a definition |
| `knowledge/knowledge_base.md` | GoZayaan's agent knowledge base (~43k tokens). Used for Product/Service Knowledge and Solution Explanation; see "Knowledge base" below | GoZayaan, when policies change |
| `knowledge/scenario_guide.md` | GoZayaan's CE Scenario Library & Handling Guide: 142 call scenarios with the handling steps GoZayaan expects. The listening pass picks the 1-3 scenarios a call matches; the scoring pass checks the agent's handling step by step against them. Made by `python import_scenarios.py "<guide>.docx"` - re-run when GoZayaan updates the guide, do not edit by hand | GoZayaan, via the import script |
| `knowledge/policies.md` | Short extra rules not in the knowledge base (greeting script, QA-specific processes). Sent with every call | You |
| `kb.py` | Splits the knowledge base into sections, builds the table of contents, selects sections | Rarely |
| `knowledge/calibration_rulings.md` | How GoZayaan QA applies the scorecard ("in situation X, criterion Y is Average") | You, after each calibration |
| `knowledge/reference_calls.jsonl` | Calls QA scored, shown to the AI as examples (filled by the API) | Automatic |
| `prompts.py` | The two prompts | Rarely |
| `pipeline.py` | The two passes, evidence verification, consistency checks | Rarely |
| `main.py` | FastAPI app (see API.md) | |
| `db.py` | SQLite storage (`data/qc.db`) and stored recordings (`data/recordings/`) | |
| `reports.py` | Calibration report, agent report, Excel export | |
| `calibrate.py` | Command-line tool: import a human QC sheet, run the AI on those calls, compare | |
| `compare_models.py` | Command-line tool: score the human-QC'd calls with several model setups, compare accuracy and cost (nothing saved to the DB) | |

## Run

```bash
pip install -r requirements.txt
cp .env.example .env          # set GOOGLE_API_KEY and QC_API_KEYS
uvicorn main:app --host 0.0.0.0 --port 8000
```

Run **one** process (no `--workers`): background jobs and SQLite are local to it. Back up `data/`.
Restart after editing `rubric.yaml`. Files in `knowledge/` are re-read for every call.

## Improving the AI (the weekly loop)

Everything that changes the AI's judgement is in `rubric.yaml` and `knowledge/`, not in code.
Every evaluation stores a `prompt_version` (a hash of the exact prompts and models), so you can
always compare before and after a change.

1. **Collect human scores.** QA evaluators send their scores and a short "why" through
   `PUT /qc/reviews/{recording_id}`. Or import a sheet they filled in the usual Excel format:
   ```bash
   python calibrate.py --sheet "qc_sheet.xlsx" --audio-dir recordings/
   ```
   This imports the human scores, scores the same recordings with the AI, and prints agreement per
   criterion, the score difference and every disagreement.
2. **Read the disagreements** (`GET /qc/reports/calibration`, or `--json-out report.json`) with the QA lead.
   For each one that will come up again, decide what applies:
   - a GoZayaan rule or process the AI didn't know → `knowledge/policies.md` (or a new `.md` file)
   - how QA applies a criterion → one line in `knowledge/calibration_rulings.md`
   - a criterion's meaning changed → `rubric.yaml`
   - a clear, typical call → mark it `use_as_reference: true` in its review
3. **Re-run the same calls** (`python calibrate.py ...` again, or `POST /qc/evaluations/{id}/rerun`)
   and check that agreement improved without other criteria getting worse.

Targets: **at least 80% exact agreement per criterion** and **mean total-score error under 0.5**.
Measure on calls the rules were *not* written from. The first 6 calls were used to write the
current rulings, so agreement on them looks better than it will on new calls.

## Knowledge base

`knowledge/knowledge_base.md` is the agent knowledge base GoZayaan gave us. The AI checks
**Product/Service Knowledge** and **Solution Explanation** against it: every fee, rule, timeline and
process the agent states is compared with what the knowledge base says.

It is too big to send with every call (~43k tokens), so by default (`QC_KB_MODE=sections`):

1. `kb.py` splits it into ~300 sections using the IDs in its headings (`Section F: …`, `F.3. …`, or bold `**F.6. …**` lines).
2. The listening pass gets the table of contents (~5k tokens, on the cheap model) and picks the
   sections the call touches (e.g. a domestic date change gets F.2, F.3, F.5).
3. The scoring pass gets only those sections, plus `QC_KB_ALWAYS_INCLUDE` (default `A.9,R.1,R.3`:
   convenience fee, refund policy, refund timeline), at most `QC_KB_MAX_SECTIONS`.
4. For those two criteria the AI quotes the exact knowledge-base sentence it relied on. Code checks the
   quote really is in that section; if it is not, the call is flagged for review. If no section covers
   the topic, the AI says "not covered" and does not penalise from its own assumptions.

Each result lists `knowledge_base_sections` (what the AI was given) and, per criterion, `kb_evidence`.

When GoZayaan updates the knowledge base, replace the file and keep the heading format with IDs.
New sections are picked up on the next call. `QC_KB_MODE=full` sends the whole file instead; use it
with `calibrate.py` to check whether section selection is missing anything.

## Models and cost

| Pass | Default | Why |
|---|---|---|
| Listening | `gemini-3.1-flash-lite` | Transcript, events, knowledge base section selection; flash-lite is good enough here |
| Scoring | `gemini-3.5-flash` | Flash-lite ignored the rulings and was about 2 points too lenient; 3.5-flash follows them much better |

Average input tokens per call on the 6 sample calls (about 5 minutes each), output about 8-9k in all cases:

| Setup | Input tokens per call |
|---|---|
| No knowledge base | ~26k |
| Knowledge base, `sections` mode (default) | ~33k (~5k of it on flash-lite) |
| Knowledge base, `full` mode | ~69k |

Both knowledge base modes agreed with the human QA about equally well on the 6 calls. Gemini's
automatic discount for repeated prompt text did not apply in testing, so do not count on it.
Change models in `.env`; the `prompt_version` changes too, so the effect shows in the calibration report.

### Providers and text-only scoring

Each pass can run on a different provider (`QC_LISTENING_PROVIDER`, `QC_SCORING_PROVIDER`):
`gemini` (GOOGLE_API_KEY), `openrouter` (OPENROUTER_API_KEY, e.g. `qwen/qwen3.8-omni-flash`, which takes
audio) or `openai` (OPENAI_API_KEY, e.g. `gpt-6-luna`, text only). `QC_SCORING_AUDIO=false` scores from the
listening notes only: the recording is sent once instead of twice, and a text model can score. Tone,
energy and pronunciation then come only from the listening pass. The API output is the same either way.

To compare setups on the human-scored calls before switching:

```bash
python compare_models.py --sheet "useful-docs/gozayan sample qc.xlsx" --audio-dir useful-docs \
    --scorer gemini:gemini-3.5-flash:audio:medium --scorer openai:gpt-6-luna:text:medium \
    --scorer openrouter:qwen/qwen3.8-omni-flash:audio
```

It listens once per call and gives every scorer the same notes, then writes `report.md` (error, bias,
agreement per criterion, cost per call) to `data/model_comparison/`. `--notes-from <earlier folder>`
reuses earlier notes, `--listener` compares listening models, `--repeats N` averages out run-to-run noise.

## Results so far (6 calls, QC sheet of 1 Nov 2025)

| Setup | Mean total-score error | AI bias |
|---|---|---|
| Demo prompt, flash-lite | 2.17 | +2.17 (too lenient) |
| Production prompt, flash-lite scoring | 1.67-1.92 | +1.5 |
| Production prompt, 3.5-flash scoring | 1.17-1.58 | +0.8 to +1.25 |

The same setup varies by up to ±1.5 points on a single call from one run to the next, so six
calls cannot tell a real improvement from noise. More human-scored calls are the next step.

Known weak spots:
- **Language Proficiency.** Audio models tend to hear the intended word, not the mispronounced one.
  The listening pass records how key words were said, and the rulings list the words QA counts as
  wrong. That list needs to grow from QA feedback.
- **"Didn't check before answering"** (Product/Service Knowledge). The AI often credits the agent with
  checking when the human QA did not.
