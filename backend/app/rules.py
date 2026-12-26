"""ALL clinic rules live here and nowhere else (routes, slots and the UI only
call these functions). Order of checks matters: the first failure wins."""
from dataclasses import dataclass
from datetime import date as Date, datetime, timedelta
from typing import Optional

from sqlmodel import Session, select

from . import clock, config
from .models import (Appointment, Doctor, DoctorSpeciality, Holiday,
                     WeeklySchedule)

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
AM_START, AM_END, PM_START, PM_END = 9 * 60, 13 * 60, 14 * 60, 18 * 60


@dataclass
class Refusal:
    code: str
    message: str
    http_status: int = 409


def to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def to_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def duration(visit_type: str) -> int:
    return config.FOLLOW_UP_MIN if visit_type == "follow_up" else config.NEW_VISIT_MIN


def end_time_for(visit_type: str, start_time: str) -> str:
    return to_hhmm(to_min(start_time) + duration(visit_type))


def _doctor_name(db: Session, doctor_id: str) -> str:
    d = db.get(Doctor, doctor_id)
    return d.name if d else doctor_id


def check_booking(db: Session, patient_id: str, doctor_id: str, speciality: str,
                  visit_type: str, date: str, start_time: str,
                  ignore_appointment_id: Optional[str] = None) -> Optional[Refusal]:
    """Return None if the booking is allowed, else the first Refusal.
    ignore_appointment_id: an appointment about to be replaced (reschedule),
    so it does not clash with its own replacement."""
    day = Date.fromisoformat(date)
    start = to_min(start_time)
    end = start + duration(visit_type)
    now = clock.now()
    weekday = DAYS[day.weekday()]
    dname = _doctor_name(db, doctor_id)

    # 1
    if start % 10 != 0:
        return Refusal("INVALID_START_TIME",
                       f"Start time {start_time} is not allowed: appointments must start on a 10-minute mark (e.g. 09:00, 09:10).")
    # 2
    start_dt = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start)
    if start_dt < now:
        return Refusal("IN_PAST", f"{date} {start_time} is already in the past (clinic time is {now:%Y-%m-%d %H:%M}).")
    # 3
    if day > now.date() + timedelta(days=config.MAX_DAYS_AHEAD):
        return Refusal("BEYOND_30_DAYS", f"{date} is more than {config.MAX_DAYS_AHEAD} days ahead. Bookings open only {config.MAX_DAYS_AHEAD} days in advance.")
    # 4
    if weekday == "Sun":
        return Refusal("CLINIC_CLOSED", f"The clinic is closed on Sundays ({date}).")
    # 5
    hol = db.get(Holiday, date)
    if hol:
        return Refusal("HOLIDAY", f"The clinic is closed on {date}: {hol.name}.")
    # 6
    if start < AM_START or AM_END <= start < PM_START or start >= PM_END:
        return Refusal("OUTSIDE_SESSION",
                       f"{start_time} is outside clinic hours. Sessions are 09:00-13:00 and 14:00-18:00 (lunch 13:00-14:00).")
    # 7
    session = "AM" if start < AM_END else "PM"
    session_end = AM_END if session == "AM" else PM_END
    if end > session_end:
        return Refusal("ENDS_AFTER_SESSION",
                       f"A {duration(visit_type)}-minute visit starting at {start_time} would end at {to_hhmm(end)}, after the {session} session closes at {to_hhmm(session_end)}.")
    # 8, 9
    sched = db.get(WeeklySchedule, (doctor_id, weekday, session))
    status = sched.status if sched else "OFF"
    if status == "OFF":
        return Refusal("DOCTOR_OFF", f"{dname} is not at the clinic on {weekday}s ({session} session).")
    if status == "SURGERY":
        return Refusal("SURGERY_SESSION", f"{dname} is in surgery on {weekday} {session} sessions and sees no OPD patients.")
    # 10
    covered = {r.speciality for r in db.exec(select(DoctorSpeciality).where(DoctorSpeciality.doctor_id == doctor_id))}
    if speciality not in covered:
        return Refusal("SPECIALITY_MISMATCH",
                       f"{dname} does not cover {speciality} (covers: {', '.join(sorted(covered))}).")
    # 11
    others = db.exec(select(Appointment).where(
        Appointment.doctor_id == doctor_id, Appointment.date == date,
        Appointment.status == "booked")).all()
    for o in others:
        if o.appointment_id == ignore_appointment_id:
            continue
        if start < to_min(o.end_time) and end > to_min(o.start_time):
            return Refusal("DOUBLE_BOOKED",
                           f"{dname} already has a booking from {o.start_time} to {o.end_time} on {date}, which overlaps {start_time}-{to_hhmm(end)}.")
    # 12
    mine = db.exec(select(Appointment).where(
        Appointment.patient_id == patient_id, Appointment.speciality == speciality,
        Appointment.status == "booked")).all()
    for m in mine:
        if m.appointment_id != ignore_appointment_id:
            return Refusal("ACTIVE_BOOKING_EXISTS",
                           f"You already have a booked {speciality} appointment on {m.date} at {m.start_time}. Cancel it first to book another.")
    # 13
    if visit_type == "follow_up":
        done = db.exec(select(Appointment).where(
            Appointment.patient_id == patient_id, Appointment.speciality == speciality,
            Appointment.status == "completed")
            .order_by(Appointment.date.desc(), Appointment.start_time.desc())).all()
        if not done:
            return Refusal("NO_PREVIOUS_VISIT",
                           f"A follow-up needs a completed {speciality} visit first, and there is none on record. Book a new visit instead.")
        if done[0].doctor_id != doctor_id:
            return Refusal("FOLLOW_UP_DIFFERENT_DOCTOR",
                           f"Your last {speciality} visit was with {_doctor_name(db, done[0].doctor_id)}, so the follow-up must be with them, not {dname}.")
    return None


def check_cancel(db: Session, actor: dict, appt: Appointment) -> Optional[Refusal]:
    if actor["role"] == "patient" and appt.patient_id != actor.get("patient_id"):
        # Deliberately vague: do not reveal anything about someone else's booking.
        return Refusal("NOT_YOUR_APPOINTMENT", "This appointment does not belong to you.", 403)
    if appt.status != "booked":
        return Refusal("NOT_ACTIVE", f"This appointment is already {appt.status} and cannot be cancelled.")
    if actor["role"] == "patient":
        start = datetime.fromisoformat(f"{appt.date}T{appt.start_time}")
        if start < clock.now() + timedelta(hours=config.PATIENT_CANCEL_HOURS):
            return Refusal("INSIDE_2_HOURS",
                           f"Your appointment starts at {appt.start_time} on {appt.date}, less than {config.PATIENT_CANCEL_HOURS} hours away. Please contact Staff.")
    return None


def check_complete(actor: dict, appt: Appointment) -> Optional[Refusal]:
    if actor["role"] != "doctor" or appt.doctor_id != actor.get("doctor_id"):
        return Refusal("NOT_YOUR_APPOINTMENT", "Only the appointment's own doctor can mark it completed.", 403)
    if appt.status != "booked":
        return Refusal("NOT_ACTIVE", f"This appointment is already {appt.status}.")
    return None
