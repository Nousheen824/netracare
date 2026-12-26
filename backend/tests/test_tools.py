"""Iteration 4, R2: the agent's tools. Seed clock is Monday 2026-11-02 10:00; 9 November is a holiday."""
import pytest
from sqlmodel import Session, select

from app import db, tools
from app.models import Appointment, UrgentCase

from .test_iter3 import built, chat, index  # noqa: F401  (fixtures: fake model and small index)


@pytest.fixture(autouse=True)
def confirm(monkeypatch):
    monkeypatch.setattr(tools, "interrupt", lambda summary: True)


def run(tool, patient="P20", **args):
    return tool.invoke(args, config={"configurable": {"patient_id": patient}})


def rows(model):
    with Session(db.get_engine()) as s:
        return s.exec(select(model)).all()


def status(appt_id):
    with Session(db.get_engine()) as s:
        return s.get(Appointment, appt_id).status


BOOK = {"doctor_id": "D3", "speciality": "Retina", "visit_type": "new", "date": "2026-11-06",
        "start_time": "09:00", "reason": "Retina check"}


def test_the_model_never_sees_a_patient_argument(client):
    for t in tools.TOOLS:
        assert not {"patient_id", "config"} & set(t.tool_call_schema.model_json_schema()["properties"]), t.name


def test_list_doctors(client):
    out = run(tools.list_doctors)
    shah = next(d for d in out if d["doctor_id"] == "D3")
    assert "Retina" in shah["specialities"] and shah["opd"]


def test_find_slots_earliest_first_at_most_ten(client):
    out = run(tools.find_slots, visit_type="new", speciality="retina", date_from="2026-11-06")
    assert len(out["slots"]) == 10
    assert out["slots"][0] == {"doctor_id": "D3", "speciality": "Retina", "date": "2026-11-06",
                               "start_time": "09:00", "doctor_name": out["slots"][0]["doctor_name"],
                               "weekday": "Friday"}


def test_find_slots_session_and_earliest_time(client):
    out = run(tools.find_slots, visit_type="new", speciality="Retina", date_from="2026-11-06",
              session="PM", earliest_time="15:00")
    assert out["slots"][0]["start_time"] == "15:00"


def test_find_slots_says_why_nothing_is_free(client):
    out = run(tools.find_slots, visit_type="new", speciality="Retina", date_from="2026-11-07")
    assert out["slots"] == [] and out["why"][0]["reason_code"] == "DOCTOR_OFF"
    out = run(tools.find_slots, visit_type="new", speciality="Retina", date_from="2026-12-20")
    assert out["why"][0]["reason_code"] == "BEYOND_30_DAYS"


def test_find_slots_when_moving_an_appointment(client):
    args = {"visit_type": "new", "doctor_id": "D1", "speciality": "Cataract", "date_from": "2026-11-04"}
    assert run(tools.find_slots, "P01", **args)["why"][0]["reason_code"] == "ACTIVE_BOOKING_EXISTS"
    assert run(tools.find_slots, "P01", replacing_appointment_id="A101", **args)["slots"]
    # someone else's ID is not honoured
    assert run(tools.find_slots, "P01", replacing_appointment_id="A102", **args)["slots"] == []


def test_book_then_my_appointments(client, chat):
    assert run(tools.book_appointment, **BOOK)["result"] == "booked"
    [a] = run(tools.my_appointments)["appointments"]
    assert (a["doctor_id"], a["date"], a["start_time"]) == ("D3", "2026-11-06", "09:00")


def test_book_refusals_are_results(client, chat):
    out = run(tools.book_appointment, **{**BOOK, "date": "2026-11-07"})
    assert out["result"] == "refused" and out["reason_code"] == "DOCTOR_OFF" and out["message"]
    assert run(tools.book_appointment, **{**BOOK, "reason": " "})["reason_code"] == "REASON_REQUIRED"


def test_book_with_a_red_flag_reason_books_nothing(client, chat):
    before = len(rows(Appointment))
    out = run(tools.book_appointment, **{**BOOK, "reason": "floor cleaner in my eye"})
    assert out["result"] == "emergency" and len(rows(Appointment)) == before
    [case] = rows(UrgentCase)
    assert case.patient_id == "P20" and case.source == "chat"


def test_book_when_the_check_cannot_run(client, chat):
    chat.flag_error = TimeoutError()
    assert run(tools.book_appointment, **BOOK)["reason_code"] == "RED_FLAG_CHECK_FAILED"


def test_cancel_own_and_late(client):
    assert run(tools.cancel_appointment, "P05", appointment_id="a105")["result"] == "cancelled"
    out = run(tools.cancel_appointment, "P03", appointment_id="A103")
    assert out["result"] == "to_staff" and status("A103") == "booked"
    [a] = run(tools.my_appointments, "P03")["appointments"]
    assert a["waiting_for_staff"]["action"] == "cancel"


def test_someone_elses_appointment_shows_nothing(client):
    for appt_id in ("A105", "A999"):
        assert run(tools.cancel_appointment, "P06", appointment_id=appt_id) == tools.NOT_YOURS
        assert run(tools.reschedule_appointment, "P06", appointment_id=appt_id, doctor_id="D2",
                   date="2026-11-06", start_time="09:00") == tools.NOT_YOURS
    assert status("A105") == "booked"


def test_reschedule_and_refused_reschedule(client):
    move = {"appointment_id": "A105", "doctor_id": "D2"}
    out = run(tools.reschedule_appointment, "P05", date="2026-11-05", start_time="09:00", **move)
    assert out["reason_code"] == "DOCTOR_OFF" and status("A105") == "booked"
    out = run(tools.reschedule_appointment, "P05", date="2026-11-07", start_time="09:00", **move)
    assert out["result"] == "rescheduled" and status("A105") == "cancelled"


def test_search_clinic_docs(client, chat):
    out = run(tools.search_clinic_docs, question="How much is a new consultation?")
    assert out["answered"] and out["sources"]
    assert "rewrite" not in chat.calls
    chat.answer = lambda ids, q: {"answer": "", "source_ids": [], "answered": False}
    out = run(tools.search_clinic_docs, question="Is there parking?")
    assert not out["answered"] and out["answer"].startswith("I don't know") and out["sources"] == []
