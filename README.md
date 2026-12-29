# NetraCare, Iterations 1 and 2: clinic booking with first LLM features

Fictional eye clinic, synthetic data only. FastAPI backend that refuses any booking breaking a clinic
rule, plus a React site for patients, staff and doctors. All rules live in `backend/app/rules.py`; the
frontend only shows the backend's messages. (A later AI agent will call the same API.)

> **Auth is not real security.** Logins have no passwords and tokens live in server memory. They only
> let the server tell roles apart and enforce ownership.

## Setup and run
```
cd backend
python -m venv .venv && .venv\Scripts\activate      # (source .venv/bin/activate on Mac/Linux)
pip install -r requirements.txt
copy .env.example .env                              # then add your key (see below); skip if .env exists
uvicorn app.main:app --reload                       # http://localhost:8000/docs
```
Appointments start empty. For demo data (past visits + upcoming bookings) set `NETRA_SEED=1` before
starting, and `CLINIC_NOW="2026-11-02 10:00"` to use the fixed test clock.

```
cd frontend
npm install
npm run dev                                         # http://localhost:5173
```
API URL defaults to `http://localhost:8000` (override with `VITE_API_URL`).

**Upgrading from iteration 1:** delete `backend/netracare.db` once. New columns are not added to an existing
database. Data pack 2 (`backend/data/pack2/`: past visits and patient profiles) loads at startup and is safe to re-run.

## API key
In `backend/.env` (listed in `.gitignore`; never commit it):
```
GEMINI_API_KEY=your key
LLM_PROVIDER=gemini          # gemini or google_genai
LLM_MODEL=gemini-3.8-flash   # the default if blank
```
Restart the server after editing. Without a key the app still starts: the fact and summary show fallbacks and
**booking is refused**, because the safety check cannot run.

The free tier allows only a few requests per day per model (20 for `gemini-3.8-flash` when tested). Every patient
login, booking and summary uses one, so use a model with more quota or a paid key for demos.

## Iteration 2
- Booking needs a reason (1-300 characters). Completing a visit needs a doctor note.
- Red-flag check (`app/red_flags.py`) runs before any clinic rule. A flagged reason shows the emergency message
  and saves an urgent case, even if the booking is then refused. The LLM never decides a booking.
- Fact of the Day and doctor summary are in `app/llm.py`.
- Endpoints: `GET /fact-of-the-day`, `GET /doctor/patients/{id}/summary`, `GET /urgent-cases`,
  `POST /urgent-cases/{id}/seen`, `POST /appointments/{id}/complete` with `{"doctor_note": "..."}`.

| Field | Patient (own) | Staff | Doctor |
|---|---|---|---|
| reason | yes | yes | own appointments |
| urgent tag | no | yes | yes |
| doctor_note | no | no | yes |
| category, why | no | yes | no |

### Decisions
- The red-flag call happens before any database query, because each transaction holds SQLite's write lock.
  The summary endpoint also releases the lock before calling the model.
- Rescheduling keeps the reason and urgent tag without a new check.
- A doctor can open a patient who has a booked or completed (not cancelled) appointment with them.
- Each LLM call has a 20 s timeout and one retry, so a failing booking can take about 40 s.
- `gemini-3.8-flash` ignores the temperature setting.
- The booking form also accepts a typed time, so a refused slot (and its red flag) can be submitted.
- If a staff booking is red-flagged but names no valid patient, the emergency message is shown but no urgent
  case can be saved.

## Tests
`cd backend && python -m pytest` runs the 38 cases in `data/stretch/rule_tests.csv` through the real API plus
`tests/test_api.py` (roles/ownership, completion + follow-up, slots, handout checklist, concurrent booking) and `tests/test_iter2.py`. All use fake models: no key or network needed.

Opt-in check on the real model (35 labelled reasons, uses quota):
```n.venv\Scripts\python scripts\check_red_flag_samples.py
```

## Demo logins
- Patient: mobile `9000000001`, name `Asha Verma` (any new mobile creates a patient)
- Doctor: pick Dr. Anand Rao (D1) from the dropdown
- Staff: any name, e.g. `Reception`

## Rules (first failure wins, in this order)
INVALID_START_TIME, IN_PAST, BEYOND_30_DAYS, CLINIC_CLOSED, HOLIDAY, OUTSIDE_SESSION, ENDS_AFTER_SESSION,
DOCTOR_OFF, SURGERY_SESSION, SPECIALITY_MISMATCH, DOUBLE_BOOKED, ACTIVE_BOOKING_EXISTS, then for follow-ups
NO_PREVIOUS_VISIT and FOLLOW_UP_DIFFERENT_DOCTOR. Cancel: NOT_YOUR_APPOINTMENT (403), NOT_ACTIVE,
INSIDE_2_HOURS (patients only; "Please contact Staff"). Complete: only the appointment's own doctor.
Refusals are HTTP 409 (403 for ownership) with `{"code", "message"}`. New visit = 20 min, follow-up = 10.

## Decisions made
- `GET /doctors` is public (the login screen's doctor dropdown needs it before login); everything else needs a token.
- Slots take an optional `patient_id` (staff) so patient-specific rules (active booking, follow-up) show correctly.
- Reschedule (stretch) is implemented: cancel + rebook in one transaction under the same rules, including the
  2-hour rule for patients; if refused, the original stays booked.
- Doctors can mark a future appointment completed (no rule forbids it). Doctors cannot book or cancel.
- Staff book walk-ins by sending `walk_in_name` + `walk_in_mobile` to `POST /appointments`.
- Race safety: every DB transaction begins with `BEGIN IMMEDIATE`; a 4-thread test confirms one winner.
- Dates/times are ISO strings in SQLite; `created_at` too (SQLModel rejects naive datetimes).
- Not built: staff approval queue, editable holidays/schedules, doctor week calendar, Docker Compose.

## Iteration 3: patient chat with RAG
The patient page has a chat that answers only from three clinic documents (`backend/data/pack3/documents/`), shows its
sources, says "I don't know" when the documents don't cover a question, and suggests which speciality to book.
It cannot see slots or book (iteration 4). Staff get a search debug panel. Code: `backend/app/rag.py`.

**One-time upgrade:** delete `backend/netracare.db` (a new `source` column on urgent cases is not added to an existing table).

### Setup
```
cd backend
.venv\Scripts\activate
pip install -r requirements.txt
```
`.env` (never committed; see `.env.example`): `LLM_PROVIDER`, `LLM_MODEL` and the key for the chat model as before, plus
`EMBEDDING_MODEL` (local sentence-transformers model, default `paraphrase-multilingual-MiniLM-L12-v2`, downloaded on first use)
and optionally `CHROMA_DIR` (default `backend/data/chroma`, gitignored). Changing `EMBEDDING_MODEL` needs a rebuild.

### Build the index (before first run, and whenever a document changes)
```
python scripts/build_index.py
```
Wipes and rebuilds the Chroma collection and prints the chunk count and sample chunks. The app never builds it; if it is missing,
chat says it can't answer just now and the log says to run this script.

### How a message is handled
Red-flag check (iteration 2 classifier) -> rewrite follow-up into a standalone question -> hybrid search (BM25 + vector, 0.5/0.5, top 4)
-> answer chain (`answer`, `source_ids`, `answered`) -> code decides: "I don't know" unless answered, ids non-empty and all retrieved.
Sources come from chunk metadata, never from the model. A red flag saves an urgent case (shown with a "From chat" tag) and nothing is answered.
If the check can't run (error, timeout, no key) nothing is answered. Nothing from the chat is stored except that urgent case.

### Decisions
- Chunks: one per `##` section (38), longer ones split at ~1000 chars with 100 overlap (40 chunks), each prefixed with file and heading.
- Answers over 120 words are retried once, then treated as an error.
- An extra `off_topic` flag lets the code give a fixed "NetraCare only looks after eyes" reply (e.g. a skin rash) with no speciality.
- Hindi/Hinglish is translated to English in the rewrite step, which makes retrieval work for it.
- Known weak spot: the vector model is small, so a vague question can miss its best chunk (e.g. "is it safe to take my scooter after the check-up" finds the Diabetic eye check procedure rather than Dilation). Use the search debug panel to see why.

### Tests and scoring
`python -m pytest` (no key or network: fake LLM, small temporary index). Opt-in on the real model and index:
`python scripts/score_chat.py` (20 questions, 20 routing samples; prints every miss).

Embedding model comparison (real LLM, `scripts/score_chat.py`): `paraphrase-multilingual-MiniLM-L12-v2` (default) scored routing R01-R10 10/10
and questions 20/20; `paraphrase-multilingual-mpnet-base-v2` fixed the scooter/Dilation source but lost R07 ("I just need new glasses"),
scoring 8/10, so MiniLM stays. Known misses with MiniLM: R15 (routes to Dry eye, expected General) and the scooter row (cites Diabetic eye check, not Dilation).


## Iteration 4: booking agent
The patient chat is now a LangGraph agent that finds free slots and books, cancels and reschedules after the
patient presses **Confirm**. Where this differs from the iteration 1 and 3 notes above, this section applies.

```
START -> red_flag --red flag or check failed--> END
             |
             v
          agent <------- tools --urgent booking reason--> emergency -> END
             |-- tool calls --^        (book, cancel, reschedule pause here: Confirm / No)
             v
            END
```

- `app/agent.py`: graph, system prompt (calendar, appointments, past visits; no notes or health details), memory.
- `app/tools.py`: 7 tools. The patient ID comes from the login through the graph config, never from the model.
- `app/services.py`: booking actions shared by the endpoints and the tools. All rules stay in `app/rules.py`.
- `POST /chat`: `{thread_id, message}` or `{thread_id, confirm}`; `pending_action` is set while a card waits.
- Memory is `InMemorySaver`: conversations are lost when the server restarts. The last 20 messages are sent.
- A patient cancel or reschedule inside 2 hours now goes to Staff (`GET /staff/approvals`, approve or reject).
- A red flag found in a chat booking reason books nothing. The booking page still books it and tags it urgent.
- The iteration 3 rewrite step is gone: the agent writes a standalone question for the document search.
- Not built: doctor leave and rebooking (R7, optional).

### Demo data
The seed appointments are in November 2026, so fix the clock. Move `netracare.db` aside first for a clean start.
```
$env:CLINIC_NOW="2026-11-02 10:00"; $env:NETRA_SEED="1"; uvicorn app.main:app --reload
```

### Checking the agent
`python -m pytest` uses a scripted model (no key or network). `python scripts/run_scenarios.py` plays the data
pack 4 scenarios on the real model, each on its own temporary database. A booking turn makes several model
calls, so a free-tier key can be rate limited: the chat then waits, or says it can't answer just now.

### Staying inside Groq's free limits
For `openai/gpt-oss-120b`: 10 requests a minute, 100 a day, 8,000 tokens a minute, 200,000 a day
(https://console.groq.com/docs/rate-limits). Requests made by each action:

| Action | Requests |
|---|---|
| Patient login / Fact of the Day | 1 for every 10 facts |
| Booking on the website | 1 |
| Clinic question in the chat | 3 (safety check, agent, answer from documents) |
| Booking in the chat | about 3, and none for Confirm or No |
| Doctor opening a patient | 1, then none until the record changes |

That is roughly 25 to 30 chat bookings a day. About one or two chat turns a minute fit under the minute limits.
`check_red_flag_samples.py` (35), `score_chat.py` (about 40) and `run_scenarios.py --all` (about 100) use a
large part of a day's allowance.
