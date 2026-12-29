"""The chat agent's tools. They call the same functions as the endpoints (services.py, slots.py), so
rules.py decides everything. A refusal is a normal result, not an error.

The patient is read from the graph's config ({"configurable": {"patient_id": ...}}). It is never a tool
argument, so the model cannot act for anyone else."""
from datetime import date as Date

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.types import interrupt
from pydantic import ValidationError
from sqlmodel import Session, select

from . import auth, clock, rag, rules, services, slots
from .db import get_engine
from .models import Appointment, Doctor, DoctorSpeciality, WeeklySchedule
from .schemas import BookIn, RescheduleIn


def _user(config: RunnableConfig) -> dict:
    return {"role": "patient", "patient_id": config["configurable"]["patient_id"]}


def _refused(code: str, message: str) -> dict:
    return {"result": "refused", "reason_code": code, "message": message}


NOT_YOURS = _refused("NOT_YOUR_APPOINTMENT", "That is not one of your appointments.")


DECLINED = {"result": "declined",
            "message": "The patient did not confirm. Nothing changed. Ask what they would like instead."}


def _confirmed(summary: str) -> bool:
    """Pauses the graph and shows the patient the card. On resume the whole tool runs again from the
    top, so nothing before this call may change data."""
    return interrupt(summary) is True


def _when(date: str, start_time: str) -> str:
    """'Fri 13 Nov, 9:00 AM'"""
    d = Date.fromisoformat(date)
    hour, minute = divmod(rules.to_min(start_time), 60)
    return f"{d:%a} {d.day} {d:%b}, {(hour - 1) % 12 + 1}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def _weekday(date: str) -> str:
    return f"{Date.fromisoformat(date):%A}"


def _appt(db: Session, a: Appointment) -> dict:
    return {"appointment_id": a.appointment_id, "doctor_id": a.doctor_id,
            "doctor_name": db.get(Doctor, a.doctor_id).name, "speciality": a.speciality,
            "visit_type": a.visit_type, "date": a.date, "weekday": _weekday(a.date),
            "start_time": a.start_time}


def _own(db: Session, config: RunnableConfig, appointment_id: str) -> Appointment | None:
    """The patient's own appointment, else None (also for an unknown ID, so nothing is revealed)."""
    a = db.get(Appointment, appointment_id.strip().upper())
    return a if a and a.patient_id == _user(config)["patient_id"] else None


def _speciality(db: Session, name: str) -> str:
    """'retina' -> 'Retina'. An unknown name is returned unchanged, so the rules can refuse it."""
    known = {s.lower(): s for s in db.exec(select(DoctorSpeciality.speciality)).all()}
    return known.get(name.strip().lower(), name.strip())


@tool
def search_clinic_docs(question: str, only_question: bool = False) -> dict:
    """Answer a question about clinic policy, fees, timings, doctors or procedures from the clinic documents.
    The question must be in English and make sense on its own. Set only_question to true when the patient's
    message asks nothing else (no booking, cancelling, moving or second question)."""
    r = rag.answer_question(question)
    return {"answered": r.kind == "answer", "answer": r.reply, "sources": r.sources}


@tool
def list_doctors() -> list[dict]:
    """List the doctors with their IDs, specialities and OPD (outpatient) sessions in a normal week."""
    with Session(get_engine()) as db:
        specs = db.exec(select(DoctorSpeciality)).all()
        week = db.exec(select(WeeklySchedule).where(WeeklySchedule.status == "OPD")).all()
        return [{"doctor_id": d.doctor_id, "name": d.name,
                 "specialities": sorted(s.speciality for s in specs if s.doctor_id == d.doctor_id),
                 "opd": [f"{w.day} {w.session}" for w in sorted(
                     week, key=lambda w: (rules.DAYS.index(w.day), w.session)) if w.doctor_id == d.doctor_id]}
                for d in db.exec(select(Doctor).order_by(Doctor.doctor_id)).all()]


@tool
def find_slots(config: RunnableConfig, visit_type: str, date_from: str, date_to: str = "",
               speciality: str = "", doctor_id: str = "", session: str = "", earliest_time: str = "",
               replacing_appointment_id: str = "") -> dict:
    """Find free appointment start times, at most 10, earliest first.
    visit_type is 'new' or 'follow_up'. Dates are YYYY-MM-DD; leave date_to empty to search one day.
    Give a speciality, a doctor_id or both. session is 'AM', 'PM' or empty; earliest_time is HH:MM or empty.
    When moving an appointment, put its ID in replacing_appointment_id."""
    try:
        first = Date.fromisoformat(date_from)
        last = Date.fromisoformat(date_to) if date_to else first
        if earliest_time:
            rules.to_min(earliest_time)
    except ValueError:
        return _refused("INVALID_INPUT", "Dates must be YYYY-MM-DD and times HH:MM.")
    session = session.strip().upper()
    if visit_type not in ("new", "follow_up") or session not in ("", "AM", "PM"):
        return _refused("INVALID_INPUT", "visit_type is 'new' or 'follow_up'; session is 'AM', 'PM' or empty.")
    if not speciality and not doctor_id:
        return _refused("INVALID_INPUT", "Give a speciality or a doctor_id.")
    today = clock.now().date()
    last = min(last, Date.fromordinal(today.toordinal() + 31))  # one day past the window, to report it
    first = max(first, today) if last >= today else first
    with Session(get_engine()) as db:
        wanted = _speciality(db, speciality) if speciality else ""
        rows = db.exec(select(DoctorSpeciality).order_by(DoctorSpeciality.doctor_id)).all()
        if doctor_id:
            covered = [r.speciality for r in rows if r.doctor_id == doctor_id]
            if not covered:
                return _refused("UNKNOWN_DOCTOR", f"There is no doctor with ID {doctor_id}. Use list_doctors.")
            pairs = [(doctor_id, wanted)] if wanted else [(doctor_id, s) for s in covered]
        else:
            pairs = [(r.doctor_id, r.speciality) for r in rows if r.speciality == wanted]
            if not pairs:
                return _refused("UNKNOWN_SPECIALITY", f"No doctor covers '{speciality}'. Use list_doctors.")
        old = _own(db, config, replacing_appointment_id) if replacing_appointment_id else None
        found, why = slots.search_slots(db, _user(config)["patient_id"], pairs, visit_type, first,
                                        max(first, last), session, earliest_time,
                                        old.appointment_id if old else None)
        for s in found:
            s["doctor_name"] = db.get(Doctor, s["doctor_id"]).name
            s["weekday"] = _weekday(s["date"])
    return {"slots": found} if found else {"slots": [], "why": why}


@tool
def my_appointments(config: RunnableConfig) -> dict:
    """The patient's upcoming appointments with their IDs, and any change waiting for Staff approval."""
    pid = _user(config)["patient_id"]
    now = clock.now()
    with Session(get_engine()) as db:
        rows = db.exec(select(Appointment).where(Appointment.patient_id == pid, Appointment.status == "booked",
                                                 Appointment.date >= now.date().isoformat())
                       .order_by(Appointment.date, Appointment.start_time)).all()
        out = []
        for a in rows:
            item = _appt(db, a)
            req = services.latest_request(db, a.appointment_id)
            if req and req.status == "pending":
                item["waiting_for_staff"] = {"action": req.action, "date": req.date, "start_time": req.start_time}
            out.append(item)
    return {"appointments": out}


@tool
def book_appointment(config: RunnableConfig, doctor_id: str, speciality: str, visit_type: str, date: str,
                     start_time: str, reason: str, note: str = "") -> dict:
    """Book a new appointment at a start time returned by find_slots. visit_type is 'new' or 'follow_up'.
    reason is the patient's own words about why they are coming. note: see the rules."""
    with Session(get_engine()) as db:
        speciality = _speciality(db, speciality)
    try:
        body = BookIn(doctor_id=doctor_id, speciality=speciality, visit_type=visit_type, date=date,
                      start_time=start_time, reason=reason)
    except ValidationError as e:
        field = str(e.errors()[0]["loc"][0])
        if field == "reason":
            return _refused("REASON_REQUIRED", "A reason for the visit (1 to 300 characters) is needed.")
        return _refused("INVALID_INPUT", f"Invalid {field}.")
    try:
        when = _when(body.date, body.start_time)
    except ValueError:
        return _refused("INVALID_DATE", "That date does not exist.")
    with Session(get_engine()) as db:
        doctor = db.get(Doctor, body.doctor_id)
        if not doctor:
            return _refused("UNKNOWN_DOCTOR", f"There is no doctor with ID {body.doctor_id}. Use list_doctors.")
        kind = "follow-up" if body.visit_type == "follow_up" else "new consultation"
        summary = (f"Book {doctor.name}, {body.speciality} {kind}, {when} "
                   f"({rules.duration(body.visit_type)} min)?")
    if not _confirmed(summary):
        return DECLINED
    try:
        with Session(get_engine()) as db:
            out = services.book(db, _user(config), body, block_red_flag=True)
    except auth.RefusalError as e:
        return _refused(e.r.code, e.r.message)
    if out.get("result") == "emergency":
        return out
    with Session(get_engine()) as db:
        return {"result": "booked", **_appt(db, db.get(Appointment, out["appointment_id"]))}


@tool
def cancel_appointment(config: RunnableConfig, appointment_id: str, note: str = "") -> dict:
    """Cancel one of the patient's appointments, by its appointment ID."""
    with Session(get_engine()) as db:
        a = _own(db, config, appointment_id)
        if not a:
            return NOT_YOURS  # refused before any card, so nothing about it is shown
        details = _appt(db, a)
    summary = (f"Cancel your {details['speciality']} appointment with {details['doctor_name']}, "
               f"{_when(details['date'], details['start_time'])}?")
    if not _confirmed(summary):
        return DECLINED
    try:
        with Session(get_engine()) as db:
            out = services.cancel(db, _user(config), details["appointment_id"])
    except auth.RefusalError as e:
        return _refused(e.r.code, e.r.message)
    if out.get("result") == "to_staff":
        return {"result": "to_staff", "reason_code": out["code"], "message": out["message"], **details}
    return {"result": "cancelled", **details}


@tool
def reschedule_appointment(config: RunnableConfig, appointment_id: str, doctor_id: str, date: str,
                           start_time: str, note: str = "") -> dict:
    """Move one of the patient's appointments to another doctor, date and start time returned by find_slots."""
    with Session(get_engine()) as db:
        old = _own(db, config, appointment_id)
        if not old:
            return NOT_YOURS
        try:
            body = RescheduleIn(doctor_id=doctor_id, speciality=old.speciality, visit_type=old.visit_type,
                                date=date, start_time=start_time)
            new_when = _when(date, start_time)
        except (ValidationError, ValueError):
            return _refused("INVALID_INPUT", "Dates must be YYYY-MM-DD and times HH:MM.")
        doctor = db.get(Doctor, doctor_id)
        if not doctor:
            return _refused("UNKNOWN_DOCTOR", f"There is no doctor with ID {doctor_id}. Use list_doctors.")
        details = _appt(db, old)
        summary = (f"Move your {old.speciality} appointment from {_when(old.date, old.start_time)} with "
                   f"{details['doctor_name']} to {new_when} with {doctor.name}?")
    if not _confirmed(summary):
        return DECLINED
    try:
        with Session(get_engine()) as db:
            out = services.reschedule(db, _user(config), details["appointment_id"], body)
    except auth.RefusalError as e:
        return _refused(e.r.code, e.r.message)
    if out.get("result") == "to_staff":
        return {"result": "to_staff", "reason_code": out["code"], "message": out["message"]}
    with Session(get_engine()) as db:
        return {"result": "rescheduled", **_appt(db, db.get(Appointment, out["appointment_id"]))}


ACTION_TOOLS = (book_appointment, cancel_appointment, reschedule_appointment)  # these change data
TOOLS = [search_clinic_docs, list_doctors, find_slots, my_appointments, *ACTION_TOOLS]
