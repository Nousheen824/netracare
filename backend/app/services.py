"""Booking actions, shared by the endpoints (routes.py) and, later, the chat agent's tools.
No clinic rules here: they call rules.py. A refusal is raised as auth.RefusalError."""
import logging
from datetime import date as Date

from sqlmodel import Session, select

from . import auth, clock, red_flags, rules
from .auth import fail
from .models import Appointment, ApprovalRequest, Doctor, Patient, UrgentCase
from .schemas import AppointmentOut, BookIn, RescheduleIn

log = logging.getLogger("netracare.services")

EMERGENCY_MESSAGE = ("What you describe needs urgent attention. Please come to the clinic now or go to the "
                     "nearest emergency department. Our staff have been notified.")
CHECK_FAILED_MESSAGE = ("We couldn't check your reason just now. Please try again, or call the clinic if "
                        "it's urgent.")
TO_STAFF_MESSAGE = ("This appointment starts in less than 2 hours, so your request has gone to Staff. "
                    "It stays booked until Staff approve it.")


def _raise(r: rules.Refusal):
    raise auth.RefusalError(r)


# ------------------------------------------------------------------ reading

def latest_request(db: Session, appt_id: str) -> ApprovalRequest | None:
    return db.exec(select(ApprovalRequest).where(ApprovalRequest.appointment_id == appt_id)
                   .order_by(ApprovalRequest.id.desc())).first()


def appointment_out(db: Session, a: Appointment, role: str) -> dict:
    """The one place that decides which fields each role may see."""
    p, d = db.get(Patient, a.patient_id), db.get(Doctor, a.doctor_id)
    out = AppointmentOut(**a.model_dump(), patient_name=p.name if p else "",
                         doctor_name=d.name if d else "").model_dump()
    if role != "doctor":
        del out["doctor_note"]
    if role not in ("staff", "doctor"):
        del out["urgent"]
    if role in ("patient", "staff"):
        req = latest_request(db, a.appointment_id)
        if req and req.status != "closed":
            out["request"] = {"action": req.action, "status": req.status,
                              "date": req.date, "start_time": req.start_time}
    return out


def get_appointment(db: Session, appt_id: str) -> Appointment:
    a = db.get(Appointment, appt_id)
    if not a:
        raise fail("NOT_FOUND", "Appointment not found.", 404)
    return a


# ------------------------------------------------------------------ booking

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


def book(db: Session, user: dict, b: BookIn, block_red_flag: bool = False) -> dict:
    """block_red_flag (the chat agent): a flagged reason saves an urgent case and books nothing.
    The booking page keeps the iteration 2 behaviour: book it and tag it urgent."""
    try:
        Date.fromisoformat(b.date)
    except ValueError:
        raise fail("INVALID_DATE", "That date does not exist.", 422)
    # Safety check first, BEFORE any database query: every transaction takes SQLite's
    # write lock (db.py), so a slow LLM call inside one would block everyone.
    if block_red_flag and red_flags.part_of_passed_message(user["patient_id"], b.reason):
        flag = red_flags.RedFlagResult(red_flag=False, category="none", why="already checked")
    else:
        try:
            flag = red_flags.check_red_flags(b.reason)
        except Exception as e:  # never book silently
            log.warning("red-flag check failed (%s)", type(e).__name__)
            raise fail("RED_FLAG_CHECK_FAILED", CHECK_FAILED_MESSAGE, 503)
    if flag.red_flag and block_red_flag:
        db.add(UrgentCase(patient_id=user["patient_id"], reason=b.reason, category=flag.category,
                          why=flag.why, source="chat"))
        db.commit()
        return {"result": "emergency", "emergency": EMERGENCY_MESSAGE}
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
    out = appointment_out(db, a, user["role"])
    db.commit()
    return out


# ------------------------------------------------------------------ cancel, reschedule

def close_requests(db: Session, appt_id: str) -> None:
    """The appointment changed some other way, so a waiting request no longer applies."""
    for req in db.exec(select(ApprovalRequest).where(ApprovalRequest.appointment_id == appt_id,
                                                     ApprovalRequest.status == "pending")).all():
        req.status, req.decided_at = "closed", clock.now().isoformat(timespec="minutes")
        db.add(req)


def _do_cancel(db: Session, a: Appointment, role: str) -> None:
    a.status, a.cancelled_by = "cancelled", role
    db.add(a)
    close_requests(db, a.appointment_id)


def _do_reschedule(db: Session, old: Appointment, b, role: str) -> Appointment:
    """cancel + new booking in ONE transaction: if the new one is refused nothing changes."""
    # Keeps the original reason and urgent tag: no new LLM call.
    new = _insert(db, old.patient_id, b, old.reason, old.urgent, ignore_id=old.appointment_id)
    for case in db.exec(select(UrgentCase).where(UrgentCase.appointment_id == old.appointment_id)).all():
        case.appointment_id = new.appointment_id
        db.add(case)
    _do_cancel(db, old, role)
    return new


def _ask_staff(db: Session, a: Appointment, action: str, target: RescheduleIn | None = None) -> dict:
    """One waiting request per appointment; asking again replaces what it asks for."""
    req = latest_request(db, a.appointment_id)
    if not req or req.status != "pending":
        req = ApprovalRequest(appointment_id=a.appointment_id, patient_id=a.patient_id, action=action)
    req.action = action
    for field in ("doctor_id", "speciality", "visit_type", "date", "start_time"):
        setattr(req, field, getattr(target, field) if target else None)
    db.add(req)
    db.flush()
    out = {"result": "to_staff", "code": "INSIDE_2_HOURS", "message": TO_STAFF_MESSAGE,
           "request_id": req.id, "appointment_id": a.appointment_id}
    db.commit()
    return out


def cancel(db: Session, user: dict, appt_id: str) -> dict:
    a = get_appointment(db, appt_id)
    r = rules.check_cancel(db, user, a)
    if r and r.code == "INSIDE_2_HOURS":
        return _ask_staff(db, a, "cancel")
    if r:
        _raise(r)
    _do_cancel(db, a, user["role"])
    out = appointment_out(db, a, user["role"])
    db.commit()
    return out


def reschedule(db: Session, user: dict, appt_id: str, b: RescheduleIn) -> dict:
    old = get_appointment(db, appt_id)
    r = rules.check_cancel(db, user, old)  # same 2-hour rule as cancelling
    if r and r.code == "INSIDE_2_HOURS":
        # Do not send Staff a move that could never be made.
        refused = rules.check_booking(db, old.patient_id, b.doctor_id, b.speciality, b.visit_type,
                                      b.date, b.start_time, old.appointment_id)
        if refused:
            _raise(refused)
        return _ask_staff(db, old, "reschedule", b)
    if r:
        _raise(r)
    new = _do_reschedule(db, old, b, user["role"])
    out = appointment_out(db, new, user["role"])
    db.commit()
    return out


# ------------------------------------------------------------------ Staff approvals

def _request_out(db: Session, req: ApprovalRequest) -> dict:
    a = db.get(Appointment, req.appointment_id)
    d = db.get(Doctor, req.doctor_id) if req.doctor_id else None
    return {**req.model_dump(), "appointment": appointment_out(db, a, "staff"),
            "new_doctor_name": d.name if d else None}


def pending_requests(db: Session) -> list[dict]:
    q = select(ApprovalRequest).where(ApprovalRequest.status == "pending").order_by(ApprovalRequest.id)
    return [_request_out(db, req) for req in db.exec(q).all()]


def decide_request(db: Session, request_id: int, approve: bool) -> dict:
    """Approve carries the action out as Staff. If it is now refused, the request stays pending."""
    req = db.get(ApprovalRequest, request_id)
    if not req:
        raise fail("NOT_FOUND", "Request not found.", 404)
    if req.status != "pending":
        raise fail("NOT_PENDING", f"This request is already {req.status}.", 409)
    if approve:
        a = get_appointment(db, req.appointment_id)
        r = rules.check_cancel(db, {"role": "staff"}, a)
        if r:
            _raise(r)
        # Marked first, so carrying it out does not close this same request.
        req.status = "approved"
        db.add(req)
        db.flush()
        if req.action == "cancel":
            _do_cancel(db, a, "staff")
        else:
            target = RescheduleIn(doctor_id=req.doctor_id, speciality=req.speciality,
                                  visit_type=req.visit_type, date=req.date, start_time=req.start_time)
            _do_reschedule(db, a, target, "staff")
    else:
        req.status = "rejected"
    req.decided_at = clock.now().isoformat(timespec="minutes")
    db.add(req)
    db.flush()
    out = _request_out(db, req)
    db.commit()
    return out
