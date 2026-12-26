"""Iteration 4, R1: a patient's cancel or reschedule inside 2 hours waits for Staff.
Seed clock is 2026-11-02 10:00; A103 (P03, Retina, Dr. Shah) is at 11:00 that day."""
from .conftest import login_patient, login_staff

MOVE = {"doctor_id": "D3", "speciality": "Retina", "visit_type": "new", "date": "2026-11-04", "start_time": "10:00"}


def mine(client, h, appt_id="A103"):
    return next(a for a in client.get("/appointments", headers=h).json() if a["appointment_id"] == appt_id)


def pending(client, staff):
    return client.get("/staff/approvals", headers=staff).json()


def test_late_cancel_waits_then_approve_cancels(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    r = client.post("/appointments/A103/cancel", headers=p)
    assert r.status_code == 202
    a = mine(client, p)
    assert a["status"] == "booked" and a["request"]["status"] == "pending"
    [req] = pending(client, staff)
    assert req["action"] == "cancel" and req["appointment"]["patient_id"] == "P03"
    assert client.post(f"/staff/approvals/{req['id']}/approve", headers=staff).status_code == 200
    a = mine(client, p)
    assert a["status"] == "cancelled" and a["request"]["status"] == "approved"
    assert pending(client, staff) == []
    again = client.post(f"/staff/approvals/{req['id']}/approve", headers=staff)
    assert again.status_code == 409 and again.json()["code"] == "NOT_PENDING"


def test_reject_leaves_the_appointment(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    rid = client.post("/appointments/A103/cancel", headers=p).json()["request_id"]
    assert client.post(f"/staff/approvals/{rid}/reject", headers=staff).status_code == 200
    a = mine(client, p)
    assert a["status"] == "booked" and a["request"]["status"] == "rejected"


def test_asking_again_replaces_the_waiting_request(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    first = client.post("/appointments/A103/cancel", headers=p).json()["request_id"]
    second = client.post("/appointments/A103/reschedule", json=MOVE, headers=p).json()["request_id"]
    assert first == second
    [req] = pending(client, staff)
    assert req["action"] == "reschedule" and req["new_doctor_name"]


def test_late_reschedule_approve_moves_it(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    rid = client.post("/appointments/A103/reschedule", json=MOVE, headers=p).json()["request_id"]
    assert mine(client, p)["status"] == "booked"
    assert client.post(f"/staff/approvals/{rid}/approve", headers=staff).status_code == 200
    appts = client.get("/appointments", headers=p).json()
    assert [(a["date"], a["start_time"]) for a in appts if a["status"] == "booked"] == [("2026-11-04", "10:00")]


def test_late_reschedule_to_a_refused_time_saves_no_request(client):
    p = login_patient(client, "P03")
    r = client.post("/appointments/A103/reschedule", json={**MOVE, "date": "2026-11-09"}, headers=p)
    assert r.status_code == 409 and r.json()["code"] == "HOLIDAY"
    assert pending(client, login_staff(client)) == []


def test_approve_refused_later_keeps_request_and_appointment(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    rid = client.post("/appointments/A103/reschedule", json=MOVE, headers=p).json()["request_id"]
    taken = client.post("/appointments", headers=staff, json={**MOVE, "patient_id": "P20", "reason": "Routine check"})
    assert taken.status_code == 201, taken.text
    r = client.post(f"/staff/approvals/{rid}/approve", headers=staff)
    assert r.status_code == 409 and r.json()["code"] == "DOUBLE_BOOKED"
    assert mine(client, p)["status"] == "booked" and len(pending(client, staff)) == 1


def test_staff_cancelling_directly_closes_the_request(client):
    p, staff = login_patient(client, "P03"), login_staff(client)
    client.post("/appointments/A103/cancel", headers=p)
    assert client.post("/appointments/A103/cancel", headers=staff).status_code == 200
    assert pending(client, staff) == [] and "request" not in mine(client, p)


def test_only_staff_see_and_decide(client):
    p = login_patient(client, "P03")
    rid = client.post("/appointments/A103/cancel", headers=p).json()["request_id"]
    assert client.get("/staff/approvals", headers=p).status_code == 403
    assert client.post(f"/staff/approvals/{rid}/approve", headers=p).status_code == 403


def test_someone_elses_late_appointment_is_refused(client):
    r = client.post("/appointments/A103/cancel", headers=login_patient(client, "P04"))
    assert r.status_code == 403 and r.json()["code"] == "NOT_YOUR_APPOINTMENT"
    assert pending(client, login_staff(client)) == []
