# Iteration 2 plan

Baseline before changes: 57 tests pass.

## Data
- `Appointment` + `reason`, `doctor_note`, `urgent`; `Patient` + `general_health`, `allergies`.
- New table `UrgentCase`.
- `loader.load_pack2()`: idempotent, called at startup, not part of the iteration 1 test fixture.
- `netracare.db` must be deleted once (`create_all` does not add columns).

## LLM (LangChain, `prompt | model | parser`)
- `app/llm.py`: lazy model factory, fact chain, summary chain.
- `app/red_flags.py`: `check_red_flags(text)` only.

## API
- Booking needs `reason`; completing needs `doctor_note`.
- New: `GET /fact-of-the-day`, `GET /doctor/patients/{id}/summary`, `GET /urgent-cases`,
  `POST /urgent-cases/{id}/seen`.
- Booking order: red-flag check (before any DB query), patient, urgent case (committed), rules, insert.
- Field visibility is decided per role in one place (`routes._out`).

## Frontend
Reason box, emergency banner, fact card, urgent list and tag, note box, summary panel.

## Verification
pytest with fake LLMs, opt-in real-model script for the 35 samples, handout section 09, `npm run build`.

## Order
data, reason and notes, fact, red flags, summary, frontend, verification.
