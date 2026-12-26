from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints

Date = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
Time = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
VisitType = Literal["new", "follow_up"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class LoginIn(BaseModel):
    role: Literal["patient", "doctor", "staff"]
    mobile: Optional[str] = None
    name: Optional[str] = None
    doctor_id: Optional[str] = None


class BookIn(BaseModel):
    doctor_id: str
    speciality: str
    visit_type: VisitType
    date: str = Date
    start_time: str = Time
    reason: Reason
    patient_id: Optional[str] = None  # staff only; patients are forced to self
    walk_in_name: Optional[str] = None  # staff only: create a walk-in patient
    walk_in_mobile: Optional[str] = None


class RescheduleIn(BaseModel):
    doctor_id: str
    speciality: str
    visit_type: VisitType
    date: str = Date
    start_time: str = Time


class CompleteIn(BaseModel):
    doctor_note: str = Field(default="", max_length=2000)


class AppointmentOut(BaseModel):
    appointment_id: str
    patient_id: str
    patient_name: str
    doctor_id: str
    doctor_name: str
    speciality: str
    visit_type: str
    date: str
    start_time: str
    end_time: str
    status: str
    cancelled_by: Optional[str] = None
    reason: Optional[str] = None
    doctor_note: Optional[str] = None
    urgent: bool = False


# ---- Iteration 3: chat. History is untrusted: roles are checked, only the last 6 are kept
# and every message is cut down in the route (see routes.chat).
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(max_length=4000)]


class ChatIn(BaseModel):
    message: ChatText
    history: list[HistoryItem] = Field(default_factory=list, max_length=50)
