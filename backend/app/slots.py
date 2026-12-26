"""Free slots. Reuses rules.check_booking so slots and bookings cannot disagree."""
from sqlmodel import Session

from . import rules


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
