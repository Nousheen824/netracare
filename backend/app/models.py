from typing import Optional

from sqlmodel import Field, SQLModel

from . import clock

# Dates and times are stored as ISO strings ("2026-11-02", "09:00") - simple, sortable.


class Doctor(SQLModel, table=True):
    doctor_id: str = Field(primary_key=True)
    name: str


class DoctorSpeciality(SQLModel, table=True):
    doctor_id: str = Field(primary_key=True, foreign_key="doctor.doctor_id")
    speciality: str = Field(primary_key=True)


class WeeklySchedule(SQLModel, table=True):
    doctor_id: str = Field(primary_key=True, foreign_key="doctor.doctor_id")
    day: str = Field(primary_key=True)  # Mon..Sat
    session: str = Field(primary_key=True)  # AM | PM
    status: str  # OPD | SURGERY | OFF


class Holiday(SQLModel, table=True):
    date: str = Field(primary_key=True)
    name: str


class Patient(SQLModel, table=True):
    patient_id: str = Field(primary_key=True)
    name: str
    mobile: str = Field(index=True, unique=True)
    year_of_birth: Optional[int] = None
    general_health: Optional[str] = None
    allergies: Optional[str] = None


class Appointment(SQLModel, table=True):
    appointment_id: str = Field(primary_key=True)
    patient_id: str = Field(foreign_key="patient.patient_id", index=True)
    doctor_id: str = Field(foreign_key="doctor.doctor_id", index=True)
    speciality: str
    visit_type: str  # new | follow_up
    date: str = Field(index=True)
    start_time: str
    end_time: str
    status: str = "booked"  # booked | cancelled | completed
    cancelled_by: Optional[str] = None  # patient | staff
    created_at: str = Field(default_factory=lambda: clock.now().isoformat(timespec='minutes'))
    reason: Optional[str] = None  # what the patient said at booking
    doctor_note: Optional[str] = None  # written on completion; doctors only
    urgent: bool = False  # set by the red-flag check; staff and doctors only


class UrgentCase(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    patient_id: str = Field(foreign_key="patient.patient_id", index=True)
    appointment_id: Optional[str] = Field(default=None, foreign_key="appointment.appointment_id")
    reason: str
    category: str
    why: str
    created_at: str = Field(default_factory=lambda: clock.now().isoformat(timespec='minutes'))
    seen_at: Optional[str] = None
    # Iteration 3: "booking" or "chat". create_all does not add columns to an existing
    # table, so netracare.db must be deleted once when upgrading.
    source: str = "booking"


class ApprovalRequest(SQLModel, table=True):
    """A patient's cancel or reschedule inside 2 hours, waiting for Staff (iteration 4)."""
    id: Optional[int] = Field(default=None, primary_key=True)
    appointment_id: str = Field(foreign_key="appointment.appointment_id", index=True)
    patient_id: str = Field(foreign_key="patient.patient_id")
    action: str  # cancel | reschedule
    # the requested new booking (reschedule only)
    doctor_id: Optional[str] = None
    speciality: Optional[str] = None
    visit_type: Optional[str] = None
    date: Optional[str] = None
    start_time: Optional[str] = None
    status: str = "pending"  # pending | approved | rejected | closed
    created_at: str = Field(default_factory=lambda: clock.now().isoformat(timespec='minutes'))
    decided_at: Optional[str] = None
