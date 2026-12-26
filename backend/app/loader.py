"""CSV -> DB. Idempotent: each table is loaded only when empty."""
import csv
from pathlib import Path

from sqlmodel import Session, SQLModel, select

from . import config
from .models import (Appointment, Doctor, DoctorSpeciality, Holiday, Patient,
                     WeeklySchedule)


def _rows(path: Path):
    with open(path, newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def _empty(db: Session, model) -> bool:
    return db.exec(select(model).limit(1)).first() is None


def init_db(engine) -> None:
    SQLModel.metadata.create_all(engine)
    d = config.DATA_DIR
    with Session(engine) as db:
        if _empty(db, Doctor):
            for r in _rows(d / "doctors.csv"):
                db.add(Doctor(doctor_id=r["doctor_id"], name=r["name"]))
                for s in r["specialities"].split(";"):
                    db.add(DoctorSpeciality(doctor_id=r["doctor_id"], speciality=s.strip()))
        if _empty(db, WeeklySchedule):
            for r in _rows(d / "weekly_schedule.csv"):
                db.add(WeeklySchedule(**r))
        if _empty(db, Holiday):
            for r in _rows(d / "holidays.csv"):
                db.add(Holiday(**r))
        if _empty(db, Patient):
            for r in _rows(d / "patients.csv"):
                db.add(Patient(patient_id=r["patient_id"], name=r["name"],
                               mobile=r["mobile"], year_of_birth=int(r["year_of_birth"])))
        db.commit()


def load_seed_appointments(engine) -> None:
    """Test/demo only: past visits and upcoming bookings."""
    with Session(engine) as db:
        rows = list(_rows(config.DATA_DIR / "stretch" / "appointments_seed.csv"))
        if any(db.get(Appointment, r["appointment_id"]) for r in rows):
            return  # already loaded
        for r in rows:
            db.add(Appointment(**r))
        db.commit()


def load_pack2(engine) -> None:
    """Past visits (as completed appointments) and patient profiles. Safe to re-run."""
    d = config.DATA_DIR / "pack2"
    with Session(engine) as db:
        for r in _rows(d / "patient_profiles.csv"):
            p = db.get(Patient, r["patient_id"])
            if p and p.general_health is None and p.allergies is None:
                p.general_health, p.allergies = r["general_health"], r["allergies"]
                db.add(p)
        for r in _rows(d / "past_visits.csv"):
            if db.get(Appointment, r["visit_id"]) is None:
                db.add(Appointment(
                    appointment_id=r["visit_id"], status="completed",
                    **{k: r[k] for k in ("patient_id", "doctor_id", "speciality", "visit_type", "date",
                                         "start_time", "end_time", "reason", "doctor_note")}))
        db.commit()


if __name__ == "__main__":  # python -m app.loader [--with-seed]
    import sys
    from .db import get_engine
    init_db(get_engine())
    load_pack2(get_engine())
    if "--with-seed" in sys.argv:
        load_seed_appointments(get_engine())
    print("loaded")
