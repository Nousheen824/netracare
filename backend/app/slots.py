"""Free slots. Reuses rules.check_booking so slots and bookings cannot disagree."""
from datetime import date as Date, timedelta

from sqlmodel import Session

from . import rules

# why nothing is free: reasons about the patient come first, clashes with other bookings last
_PATIENT_CODES = ("ACTIVE_BOOKING_EXISTS", "NO_PREVIOUS_VISIT", "FOLLOW_UP_DIFFERENT_DOCTOR")
_STARTS = {"AM": range(rules.AM_START, rules.AM_END, 10), "PM": range(rules.PM_START, rules.PM_END, 10)}


def search_slots(db: Session, patient_id: str, doctors: list[tuple[str, str]], visit_type: str,
                 date_from: Date, date_to: Date, session: str = "", earliest_time: str = "",
                 ignore_appointment_id: str | None = None, limit: int = 10):
    """Earliest free starts for the (doctor_id, speciality) pairs. Every candidate goes through
    rules.check_booking. Returns (slots, refusals); refusals is filled only when nothing is free."""
    slots, refusals = [], {}
    sessions = [session] if session else ["AM", "PM"]
    earliest = rules.to_min(earliest_time) if earliest_time else 0
    day = date_from
    while day <= date_to and len(slots) < limit:
        for start in (s for name in sessions for s in _STARTS[name] if s >= earliest):
            t = rules.to_hhmm(start)
            for doctor_id, speciality in doctors:
                r = rules.check_booking(db, patient_id, doctor_id, speciality, visit_type,
                                        day.isoformat(), t, ignore_appointment_id)
                if r is None:
                    slots.append({"doctor_id": doctor_id, "speciality": speciality,
                                  "date": day.isoformat(), "start_time": t})
                else:
                    refusals.setdefault(r.code, r.message)
            if len(slots) >= limit:
                break
        day += timedelta(days=1)
    if slots:
        return slots[:limit], []
    order = sorted(refusals, key=lambda c: (c not in _PATIENT_CODES, c == "DOUBLE_BOOKED"))
    return [], [{"reason_code": c, "message": refusals[c]} for c in order[:3]]


def free_slots(db: Session, patient_id: str, doctor_id: str, date: str,
               speciality: str, visit_type: str, step: int = 10):
    slots, first_refusal = [], {}
    for start in range(rules.AM_START, rules.PM_END, step):
        t = rules.to_hhmm(start)
        r = rules.check_booking(db, patient_id, doctor_id, speciality, visit_type, date, t)
        if r is None:
            slots.append({"start": t, "end": rules.end_time_for(visit_type, t)})
        elif start in (rules.AM_START, rules.PM_START):  # one explanation per session
            first_refusal[start] = r.message
    reason = None
    if not slots:
        msgs = list(dict.fromkeys(first_refusal.values()))
        reason = " ".join(msgs) or "No free slots on this day."
    return slots, reason
