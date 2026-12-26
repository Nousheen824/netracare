# PLAN

## Tables (SQLModel, SQLite; dates/times stored as ISO strings)
Doctor, DoctorSpeciality, WeeklySchedule, Holiday, Patient, Appointment (see `backend/app/models.py`).

## Where things live
- `rules.py`: ALL clinic rules (`check_booking`, `check_cancel`, `check_complete`). Nothing else decides allow/refuse.
- `slots.py`: loops 10-minute marks and keeps those where `check_booking` returns None.
- `clock.py`: only reader of the time (`CLINIC_NOW` override).
- `db.py`: every transaction starts `BEGIN IMMEDIATE` (race safety).
- `auth.py`: login + role dependencies. `routes.py`: thin endpoints mapping Refusal -> HTTP.

## Endpoints
POST /login, GET /doctors (public), GET /patients (staff), GET /slots, POST /appointments,
GET /appointments, GET /appointments/{id}, POST /appointments/{id}/cancel|complete|reschedule, GET /health.

## Checkpoints
1. [x] Data pack + loader
2. [x] Rules + slots + routes; 57 pytest tests green (38 CSV cases + API tests incl. concurrency)
3. [x] Frontend written (React/Vite/TS) - NOT built here, Node is not installed on this machine
4. [x] README
