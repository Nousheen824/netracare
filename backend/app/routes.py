"""Endpoints. No clinic rules here: they call rules.py and map Refusals to HTTP."""
import logging
from datetime import date as Date

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from . import auth, clock, llm, rag, red_flags, rules, slots
from .auth import fail, require_roles
from .db import get_engine, get_session
from .models import Appointment, Doctor, DoctorSpeciality, Patient, UrgentCase
from .schemas import AppointmentOut, BookIn, ChatIn, CompleteIn, LoginIn, RescheduleIn

router = APIRouter()
Any = Depends(auth.current_user)
log = logging.getLogger("netracare.routes")

EMERGENCY_MESSAGE = ("What you describe needs urgent attention. Please come to the clinic now or go to the "
                     "nearest emergency department. Our staff have been notified.")
CHECK_FAILED_MESSAGE = ("We couldn't check your reason just now. Please try again, or call the clinic if "
                        "it's urgent.")


def _raise(r: rules.Refusal):
    raise auth.RefusalError(r)


def _out(db: Session, a: Appointment, role: str) -> dict:
    """The one place that decides which fields each role may see."""
    p, d = db.get(Patient, a.patient_id), db.get(Doctor, a.doctor_id)
    out = AppointmentOut(**a.model_dump(), patient_name=p.name if p else "",
                         doctor_name=d.name if d else "").model_dump()
    if role != "doctor":
        del out["doctor_note"]
    if role not in ("staff", "doctor"):
        del out["urgent"]
    return out


def _get_appt(db: Session, appt_id: str) -> Appointment:
    a = db.get(Appointment, appt_id)
    if not a:
        raise fail("NOT_FOUND", "Appointment not found.", 404)
    return a


def _visible(user: dict, a: Appointment) -> bool:
    if user["role"] == "patient":
        return a.patient_id == user["patient_id"]
    if user["role"] == "doctor":
        return a.doctor_id == user["doctor_id"]
    return True


def _next_id(db: Session) -> str:
    nums = [int(i[1:]) for i in db.exec(select(Appointment.appointment_id)).all()
            if i.startswith("A") and i[1:].isdigit()]
    return f"A{max(nums + [0]) + 1:03d}"


def _insert(db: Session, patient_id: str, b, reason: str | None, urgent: bool,
            ignore_id=None) -> Appointment:
    """check-then-insert. Caller's session is already inside BEGIN IMMEDIATE
    (see db.py), so no other booking can slip in between."""
    r = rules.check_booking(db, patient_id, b.doctor_id, b.speciality, b.visit_type,
                            b.date, b.start_time, ignore_id)
    if r:
        _raise(r)
    a = Appointment(appointment_id=_next_id(db), patient_id=patient_id, doctor_id=b.doctor_id,
                    speciality=b.speciality, visit_type=b.visit_type, date=b.date,
                    start_time=b.start_time, end_time=rules.end_time_for(b.visit_type, b.start_time),
                    reason=reason, urgent=urgent)
    db.add(a)
    db.flush()
    return a


@router.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")  # the API has no home page; send browsers to the docs


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_session)):
    token, user = auth.login(db, body)
    return {"token": token, "user": user}


@router.get("/doctors")
def doctors(db: Session = Depends(get_session)):
    specs = db.exec(select(DoctorSpeciality)).all()
    return [{"doctor_id": d.doctor_id, "name": d.name,
             "specialities": sorted(s.speciality for s in specs if s.doctor_id == d.doctor_id)}
            for d in db.exec(select(Doctor).order_by(Doctor.doctor_id)).all()]


@router.get("/patients")
def patients(_: dict = Depends(require_roles("staff")), db: Session = Depends(get_session)):
    return [{"patient_id": p.patient_id, "name": p.name, "mobile": p.mobile}
            for p in db.exec(select(Patient).order_by(Patient.patient_id)).all()]


@router.get("/slots")
def get_slots(doctor_id: str, date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"), speciality: str = "",
              visit_type: str = Query("new", pattern="^(new|follow_up)$"),
              patient_id: str | None = None,
              user: dict = Depends(require_roles("patient", "staff")), db: Session = Depends(get_session)):
    pid = user["patient_id"] if user["role"] == "patient" else (patient_id or "")
    s, reason = slots.free_slots(db, pid, doctor_id, date, speciality, visit_type)
    return {"slots": s, "reason": reason}


@router.post("/appointments", status_code=201)
def book(b: BookIn, user: dict = Depends(require_roles("patient", "staff")),
         db: Session = Depends(get_session)):
    try:
        Date.fromisoformat(b.date)
    except ValueError:
        raise fail("INVALID_DATE", "That date does not exist.", 422)
    # Safety check first, BEFORE any database query: every transaction takes SQLite's
    # write lock (db.py), so a slow LLM call inside one would block everyone.
    try:
        flag = red_flags.check_red_flags(b.reason)
    except Exception as e:  # never book silently
        log.warning("red-flag check failed (%s)", type(e).__name__)
        raise fail("RED_FLAG_CHECK_FAILED", CHECK_FAILED_MESSAGE, 503)
    try:
        out = _book(db, b, user, flag)
    except auth.RefusalError as e:
        if flag.red_flag:
            e.emergency = EMERGENCY_MESSAGE
        raise
    if flag.red_flag:
        out = {"emergency": EMERGENCY_MESSAGE, **out}
    return out


def _book(db: Session, b: BookIn, user: dict, flag) -> dict:
    if user["role"] == "patient":
        pid = user["patient_id"]  # forced to self whatever the body says
    elif b.walk_in_name and b.walk_in_mobile:
        pid = auth.find_or_create_patient(db, b.walk_in_mobile, b.walk_in_name).patient_id
    elif b.patient_id and db.get(Patient, b.patient_id):
        pid = b.patient_id
    else:
        raise fail("PATIENT_REQUIRED", "Staff must choose an existing patient or give a walk-in name and mobile.", 422)
    case = None
    if flag.red_flag:
        case = UrgentCase(patient_id=pid, reason=b.reason, category=flag.category, why=flag.why)
        db.add(case)
        db.commit()  # committed now so a refusal below cannot roll it back
    a = _insert(db, pid, b, b.reason, flag.red_flag)
    if case:
        case.appointment_id = a.appointment_id
        db.add(case)
    out = _out(db, a, user["role"])
    db.commit()
    return out


@router.get("/appointments")
def list_appointments(date: str | None = None, doctor_id: str | None = None, patient_id: str | None = None,
                      user: dict = Any, db: Session = Depends(get_session)):
    if user["role"] == "patient":
        if patient_id and patient_id != user["patient_id"]:
            raise fail("NOT_YOUR_APPOINTMENT", "You can only view your own appointments.", 403)
        patient_id = user["patient_id"]
    if user["role"] == "doctor":
        if doctor_id and doctor_id != user["doctor_id"]:
            raise fail("FORBIDDEN", "You can only view your own schedule.", 403)
        doctor_id = user["doctor_id"]
    q = select(Appointment).order_by(Appointment.date, Appointment.start_time)
    if date:
        q = q.where(Appointment.date == date)
    if doctor_id:
        q = q.where(Appointment.doctor_id == doctor_id)
    if patient_id:
        q = q.where(Appointment.patient_id == patient_id)
    return [_out(db, a, user["role"]) for a in db.exec(q).all()]


@router.get("/appointments/{appt_id}")
def get_appointment(appt_id: str, user: dict = Any, db: Session = Depends(get_session)):
    a = _get_appt(db, appt_id)
    if not _visible(user, a):
        raise fail("NOT_YOUR_APPOINTMENT", "This appointment does not belong to you.", 403)
    return _out(db, a, user["role"])


@router.post("/appointments/{appt_id}/cancel")
def cancel(appt_id: str, user: dict = Depends(require_roles("patient", "staff")),
           db: Session = Depends(get_session)):
    a = _get_appt(db, appt_id)
    r = rules.check_cancel(db, user, a)
    if r:
        _raise(r)
    a.status, a.cancelled_by = "cancelled", user["role"]
    db.add(a)
    out = _out(db, a, user["role"])
    db.commit()
    return out


@router.post("/appointments/{appt_id}/complete")
def complete(appt_id: str, b: CompleteIn | None = None, user: dict = Depends(require_roles("doctor")),
             db: Session = Depends(get_session)):
    a = _get_appt(db, appt_id)
    r = rules.check_complete(user, a)
    if r:
        _raise(r)
    note = b.doctor_note.strip() if b else ""
    if not note:
        raise fail("NOTE_REQUIRED", "A note is required to mark a visit completed.", 422)
    a.status, a.doctor_note = "completed", note
    db.add(a)
    out = _out(db, a, user["role"])
    db.commit()
    return out


@router.post("/appointments/{appt_id}/reschedule")
def reschedule(appt_id: str, b: RescheduleIn, user: dict = Depends(require_roles("patient", "staff")),
               db: Session = Depends(get_session)):
    """cancel + new booking in ONE transaction. If either is refused nothing
    changes (rollback), so the original appointment is kept."""
    old = _get_appt(db, appt_id)
    r = rules.check_cancel(db, user, old)  # same 2-hour rule as cancelling
    if r:
        _raise(r)
    # Keeps the original reason and urgent tag: no new LLM call.
    new = _insert(db, old.patient_id, b, old.reason, old.urgent, ignore_id=old.appointment_id)
    for case in db.exec(select(UrgentCase).where(UrgentCase.appointment_id == old.appointment_id)).all():
        case.appointment_id = new.appointment_id
        db.add(case)
    old.status, old.cancelled_by = "cancelled", user["role"]
    db.add(old)
    out = _out(db, new, user["role"])
    db.commit()
    return out



def _case_out(db: Session, c: UrgentCase) -> dict:
    p = db.get(Patient, c.patient_id)
    a = db.get(Appointment, c.appointment_id) if c.appointment_id else None
    return {**c.model_dump(), "patient_name": p.name if p else "", "patient_mobile": p.mobile if p else "",
            "appointment": f"{a.date} {a.start_time} ({a.status})" if a else None}


@router.get("/urgent-cases")
def urgent_cases(_: dict = Depends(require_roles("staff")), db: Session = Depends(get_session)):
    q = select(UrgentCase).where(UrgentCase.seen_at == None).order_by(UrgentCase.id.desc())  # noqa: E711
    return [_case_out(db, c) for c in db.exec(q).all()]


@router.post("/urgent-cases/{case_id}/seen")
def urgent_case_seen(case_id: int, _: dict = Depends(require_roles("staff")),
                     db: Session = Depends(get_session)):
    c = db.get(UrgentCase, case_id)
    if not c:
        raise fail("NOT_FOUND", "Urgent case not found.", 404)
    c.seen_at = c.seen_at or clock.now().isoformat(timespec="minutes")
    db.add(c)
    out = _case_out(db, c)
    db.commit()
    return out


CHAT_CHECK_FAILED = ("We couldn't check your message just now. Please try again, or call the clinic if "
                     "it's urgent.")
HISTORY_MAX, HISTORY_CHARS = 6, 600


@router.post("/chat")
def chat(body: ChatIn, user: dict = Depends(require_roles("patient"))):
    """Patient chat. Order: 1 red-flag check, 2 rewrite, 3 hybrid search, 4 answer, 5 code decides.
    Nothing is saved except an urgent case on a red flag. The session is opened only then, so no
    database lock is held during the slow LLM calls."""
    history = [{"role": h.role, "content": h.content.strip()[:HISTORY_CHARS]} for h in body.history[-HISTORY_MAX:]]
    # 1. Red-flag check on the patient's own message, before anything else.
    try:
        flag = red_flags.check_red_flags(body.message)
    except Exception as e:  # includes a missing key: never answer unchecked
        log.warning("chat: red-flag check failed (%s)", type(e).__name__)
        return {"reply": CHAT_CHECK_FAILED, "sources": [], "kind": "error"}
    if flag.red_flag:
        with Session(get_engine()) as db:
            db.add(UrgentCase(patient_id=user["patient_id"], reason=body.message, category=flag.category,
                              why=flag.why, source="chat"))
            db.commit()
        return {"reply": EMERGENCY_MESSAGE, "sources": [], "kind": "emergency", "emergency": True}
    return rag.answer_message(body.message, history).out()


@router.get("/staff/search-debug")
def search_debug(q: str = Query(min_length=1, max_length=500), _: dict = Depends(require_roles("staff"))):
    q = q.strip()
    if not q:
        raise fail("INVALID_INPUT", "Type a question to search for.", 422)
    try:
        return rag.get_index().debug(q)
    except Exception as e:
        log.error("search-debug: knowledge base not available (%s). Run: python scripts/build_index.py", type(e).__name__)
        raise fail("INDEX_MISSING", "The knowledge base has not been built. Run: python scripts/build_index.py", 503)


@router.get("/fact-of-the-day")
def fact_of_the_day(previous: str = Query("", max_length=600),
                    _: dict = Depends(require_roles("patient"))):
    return {"fact": llm.next_fact(previous), "caveat": llm.CAVEAT}


@router.get("/doctor/patients/{patient_id}/summary")
def patient_summary(patient_id: str, user: dict = Depends(require_roles("doctor")),
                    db: Session = Depends(get_session)):
    mine = db.exec(select(Appointment).where(
        Appointment.patient_id == patient_id, Appointment.doctor_id == user["doctor_id"],
        Appointment.status != "cancelled").order_by(Appointment.date, Appointment.start_time)).all()
    if not mine:
        raise fail("FORBIDDEN", "You can only open patients who have an appointment with you.", 403)
    p = db.get(Patient, patient_id)
    today = clock.now().date().isoformat()
    upcoming = next((a for a in mine if a.status == "booked" and a.date >= today), None)
    done = db.exec(select(Appointment).where(
        Appointment.patient_id == patient_id, Appointment.status == "completed")
        .order_by(Appointment.date.desc(), Appointment.start_time.desc())).all()
    names = {d.doctor_id: d.name for d in db.exec(select(Doctor)).all()}
    visits = [{"date": a.date, "doctor_name": names.get(a.doctor_id, a.doctor_id),
               "speciality": a.speciality, "note": a.doctor_note} for a in done]

    lines = []
    if p.year_of_birth:
        lines.append(f"Age: {clock.now().year - p.year_of_birth}")
    if p.general_health:
        lines.append(f"General health: {p.general_health}")
    if p.allergies:
        lines.append(f"Allergies: {p.allergies}")
    if upcoming and upcoming.reason:
        lines.append(f"Reason for the next visit with {names[user['doctor_id']]} "
                     f"({upcoming.date}): {upcoming.reason}")
    lines.append("Completed visits, newest first:" if visits else "Completed visits: none")
    lines += [f"- {v['date']}, {v['doctor_name']} ({v['speciality']}): {v['note'] or 'no note recorded'}"
              for v in visits]
    db.rollback()  # release SQLite's write lock before the slow LLM call
    return {"summary": llm.summarise("\n".join(lines), bool(visits)), "visits": visits}
