# PLAN4: Iteration 4, booking agent (on top of iterations 1 to 3)

Source: `iteration_4/NetraCare-Iteration-4.html` and `iteration_4/data-pack-04/`.

Baseline: 114 backend tests pass. `langgraph` 1.3.3 is already in `backend/.venv` (add it to `requirements.txt`).
Python is `backend\.venv\Scripts\python.exe` (plain `python` is not on PATH).

## What changes

| File | Change |
|---|---|
| `app/services.py` (new) | Book, cancel, reschedule, approve and find-slots logic moved out of `routes.py`, so endpoints and tools call the same functions |
| `app/tools.py` (new) | The 7 tools |
| `app/agent.py` (new) | Graph, system prompt, checkpointer, turn handling |
| `app/models.py` | `ApprovalRequest` table. It is new, so `netracare.db` does not need deleting |
| `app/routes.py`, `app/schemas.py` | New `/chat` contract, `/staff/approvals` endpoints |
| `app/slots.py` | Date range, AM/PM, ignore-appointment, reason codes |
| `app/rag.py` | Answer a question without the rewrite step; new booking wording; share the speciality routing text |
| `ChatPanel.tsx` | `thread_id`, confirmation card |
| `PatientView.tsx`, `StaffView.tsx` | Request status; approvals list |

`rules.py` stays the only place with clinic rules. Only the patient 2-hour message changes.

## Steps (times are the handout's budget)

### 0. Setup (30 min)
- `git init` and commit iterations 1 to 3. Check `.env` is not staged.
- Copy `iteration_4/data-pack-04/documents/clinic_policy_faq.md` over `backend/data/pack3/documents/`, then run `scripts\build_index.py`.
- Spike, throwaway script: with the model in `.env`, bind one tool, call it, `interrupt()`, resume. Also check that a new message on an interrupted thread starts again from START. If tool calls are unreliable or the free quota is too small, change `LLM_MODEL` now.

### 1. API: services, reschedule, approvals (35 min, R1)
- Move the logic into `services.py` with no behaviour change. All tests still pass.
- Reschedule already exists and is atomic. Keep it.
- Patient cancel or reschedule inside 2 hours: save an `ApprovalRequest` (appointment, action, target slot, status) and return `{"result": "to_staff"}`. The appointment stays `booked`.
  - One waiting request per appointment; asking again replaces what it asks for.
  - Reschedule: check the target slot when the request is made, and again on approve.
  - Approve runs the action as Staff. If it is now refused, show why and leave the request pending.
- `GET /staff/approvals`, `POST /staff/approvals/{id}/approve` and `/reject`.
- Update the tests that expect "Please contact Staff" (`test_api.py`, `test_rules_csv.py`; rows T32 and T37 already say `to_staff`).

### 2. Tools (40 min, R2)
- `search_clinic_docs`, `list_doctors`, `find_slots`, `my_appointments`, `book_appointment`, `cancel_appointment`, `reschedule_appointment`.
- Patient ID comes from `RunnableConfig`, never from a tool argument.
- Short structured results. A refusal is a result with `reason_code` and `message`.
- `find_slots` takes an optional `replacing_appointment_id`. Without it, "make it the afternoon" finds nothing, because the existing booking trips `ACTIVE_BOOKING_EXISTS`.
- `find_slots` returns at most 10, earliest first, and says why when there are none.
- Test each tool directly: one success, one refusal, one other patient's appointment.

### 3. Agent graph and prompt (50 min, R3)
```
START -> red_flag --flag or check failed--> END
             |
             v
          agent <----- tools
             |-- tool calls --^
             v
            END
```
- Prompt is rebuilt from the database on every turn: today and time, 30-day calendar with open/holiday, patient name and age, upcoming appointments, past visits. No doctor notes, no health profile.
- Prompt rules as listed in R3. Routing text is the same as iteration 3.
- Step limit through `recursion_limit`; show the handout's "I can't finish that" message.
- Allow one action tool per model reply, enforced in code.

### 4. Memory (part of step 3, R4)
- `InMemorySaver`, keyed by `patient_id:thread_id`, so one patient cannot open another's thread.
- Send the last 20 messages, trimmed so a tool call is never separated from its result.
- Remove the rewrite step; the agent passes a standalone English question to the docs tool.

### 5. Confirmation card (30 min, R5)
- The three action tools call `interrupt()` before the API. Code before it must only read, because it runs again on resume.
- The card text is built by code from the database, not written by the model.
- Another patient's appointment ID is refused before any card, so nothing about it is shown.
- `POST /chat` takes `{thread_id, message}` or `{thread_id, confirm}` and returns `pending_action` while waiting. A confirm with nothing waiting does nothing.
- A typed message while waiting counts as No: run the red-flag check, record the tool call as declined, then handle the message.
- Do the same repair for a tool call left unfinished by the step limit or an error.

### 6. Red flags, sources, frontend (R6, inside the same budgets)
- The red-flag node runs on every typed message and saves the urgent case. If the check fails, nothing is answered or done.
- If the booking reason itself is flagged inside the chat: save the urgent case, show the emergency message, book nothing. The web form keeps its iteration 2 behaviour.
- Code adds *Sources:* from this turn's docs results, and passes "I don't know" word for word.
- "Price and book me" must show the fee answer and sources together with the card.
- Frontend: card with Confirm and No, new `thread_id` on New chat, refresh appointments after an action, approval status, Staff approvals list.

### 7. Verify (55 min)
- Automated tests with a scripted fake model that returns tool calls: no booking before Confirm, decline, cross-patient, red flag, approvals.
- Work through every row of section 10 by hand, printing each tool call.
- Demo data needs a fixed clock, because the seed appointments are in November 2026:
  ```
  $env:CLINIC_NOW="2026-11-02 10:00"; $env:NETRA_SEED="1"
  ```
  Start from a fresh database (move `netracare.db` aside first).
- README: run steps and graph sketch. Demo video of 4 minutes or less.

## Optional, only after R1 to R6 pass
1. Scenario script for the 24 rows of `agent_scenarios.csv` (iteration 5 reuses it).
2. R7 doctor leave: leave table, `DOCTOR_ON_LEAVE` in `rules.py`, `proposed` status that holds the slot, Staff rebooking list, checked against `leave_scenarios.csv`.
