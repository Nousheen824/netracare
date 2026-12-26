import pytest

from .conftest import login_doctor, login_patient, login_staff

WED_RAO = "2026-11-04"


def book(client, h, **kw):
    body = {"doctor_id": "D1", "speciality": "Cataract", "visit_type": "new",
            "date": WED_RAO, "start_time": "09:00", "reason": "Routine check", **kw}
    return client.post("/appointments", json=body, headers=h)


def test_r1_login_and_doctors(client):
    h = login_patient(client, "P01")
    r = client.get("/doctors", headers=h)
    assert r.status_code == 200 and len(r.json()) == 5
    assert client.get("/doctors").status_code == 200  # public: the login screen needs it
    bad = client.post("/login", json={"role": "patient", "mobile": "9000000001", "name": "Wrong Name"})
    assert bad.status_code == 401
    new = client.post("/login", json={"role": "patient", "mobile": "9111111111", "name": "New Person"})
    assert new.json()["user"]["patient_id"] == "P26"


def test_r2_followup_flow(client):
    p = login_patient(client, "P17")
    appt = book(client, p).json()
    rao, iyer = login_doctor(client, "D1"), login_doctor(client, "D2")
    # wrong doctor cannot complete
    note = {"doctor_note": "Seen."}
    r = client.post(f"/appointments/{appt['appointment_id']}/complete", headers=iyer, json=note)
    assert r.status_code == 403
    assert client.post(f"/appointments/{appt['appointment_id']}/complete", headers=rao, json=note).status_code == 200
    # completing twice -> NOT_ACTIVE
    r = client.post(f"/appointments/{appt['appointment_id']}/complete", headers=rao, json=note)
    assert r.json()["code"] == "NOT_ACTIVE"
    bad = book(client, p, doctor_id="D2", visit_type="follow_up", start_time="11:00")
    assert bad.status_code == 409 and bad.json()["code"] == "FOLLOW_UP_DIFFERENT_DOCTOR"
    good = book(client, p, visit_type="follow_up", date="2026-11-05", start_time="14:00")
    assert good.status_code == 201 and good.json()["end_time"] == "14:10"


def test_r3_ownership(client):
    a, b = login_patient(client, "P01"), login_patient(client, "P02")
    # A102 belongs to P02
    assert client.get("/appointments/A102", headers=a).status_code == 403
    assert client.post("/appointments/A102/cancel", headers=a).status_code == 403
    assert client.get("/appointments?patient_id=P02", headers=a).status_code == 403
    assert {x["patient_id"] for x in client.get("/appointments", headers=a).json()} == {"P01"}
    assert client.get("/appointments/A102", headers=b).status_code == 200
    # doctors see only their own schedule
    rao = login_doctor(client, "D1")
    assert client.get("/appointments?doctor_id=D2", headers=rao).status_code == 403
    assert {x["doctor_id"] for x in client.get("/appointments", headers=rao).json()} == {"D1"}
    # patient_id in body is ignored for patients
    r = book(client, a, patient_id="P02", speciality="General", start_time="10:00")
    assert r.json()["patient_id"] == "P01"


def test_r4_slots_follow_bookings(client):
    p17, p19 = login_patient(client, "P17"), login_patient(client, "P19")
    q = "/slots?doctor_id=D1&speciality=Cataract&visit_type=new&date="
    thu = client.get(q + "2026-11-05", headers=p17).json()
    assert [s for s in thu["slots"] if s["start"] < "13:00"] == []
    assert any(s["start"] == "14:00" for s in thu["slots"])
    starts = lambda h: {s["start"] for s in client.get(q + WED_RAO, headers=h).json()["slots"]}
    assert "09:00" in starts(p19)
    appt = book(client, p17).json()
    assert "09:00" not in starts(p19)
    assert client.post(f"/appointments/{appt['appointment_id']}/cancel", headers=p17).status_code == 200
    assert "09:00" in starts(p19)
    assert book(client, p19).status_code == 201
    sun = client.get(q + "2026-11-08", headers=p17).json()
    assert sun["slots"] == [] and "Sunday" in sun["reason"]


@pytest.mark.parametrize("who,body,code", [
    ("P17", dict(date="2026-11-03", start_time="09:00"), "DOUBLE_BOOKED"),
    ("P17", dict(date="2026-11-05", start_time="10:00"), "SURGERY_SESSION"),
    ("P17", dict(doctor_id="D2", date="2026-11-05", start_time="10:00"), "DOCTOR_OFF"),
    ("P17", dict(date="2026-11-08"), "CLINIC_CLOSED"),
    ("P17", dict(date="2026-11-09"), "HOLIDAY"),
    ("P17", dict(date="2026-11-03", start_time="13:30"), "OUTSIDE_SESSION"),
    ("P17", dict(date="2026-11-03", start_time="12:50"), "ENDS_AFTER_SESSION"),
    ("P17", dict(date="2026-11-02", start_time="09:00"), "IN_PAST"),
    ("P17", dict(date="2026-12-03"), "BEYOND_30_DAYS"),
    ("P17", dict(doctor_id="D4", speciality="Glaucoma"), "SPECIALITY_MISMATCH"),
    ("P01", dict(date="2026-11-04", start_time="11:00"), "ACTIVE_BOOKING_EXISTS"),
    ("P17", dict(visit_type="follow_up"), "NO_PREVIOUS_VISIT"),
])
def test_r5_checklist_refusals(client, who, body, code):
    r = book(client, login_patient(client, who), **body)
    assert r.status_code == 409 and r.json()["code"] == code, r.text
    assert r.json()["message"]


def test_r5_12_50_followup_allowed(client):
    # P18 completed Cataract with Rao (A006): 10-minute follow-up fits at 12:50
    r = book(client, login_patient(client, "P18"), visit_type="follow_up", start_time="12:50")
    assert r.status_code == 201 and r.json()["end_time"] == "13:00"


def test_r5_cancel_rules_and_staff_walkin(client):
    r = client.post("/appointments/A103/cancel", headers=login_patient(client, "P03"))
    assert r.status_code == 409 and r.json()["code"] == "INSIDE_2_HOURS" and "Please contact Staff" in r.json()["message"]
    staff = login_staff(client)
    assert client.post("/appointments/A103/cancel", headers=staff).status_code == 200
    assert client.post("/appointments/A103/cancel", headers=staff).json()["code"] == "NOT_ACTIVE"
    w = client.post("/appointments", headers=staff, json={
        "doctor_id": "D1", "speciality": "General", "visit_type": "new", "date": "2026-11-04",
        "start_time": "10:00", "reason": "Walk-in check", "walk_in_name": "Walk In", "walk_in_mobile": "9222222222"})
    assert w.status_code == 201 and w.json()["patient_name"] == "Walk In"
    # doctors cannot book
    assert client.post("/appointments", headers=login_doctor(client, "D1"), json={}).status_code in (403, 422)


def test_two_bookings_for_same_slot_only_one_wins(client):
    from concurrent.futures import ThreadPoolExecutor
    hs = [login_patient(client, p) for p in ("P17", "P19", "P20", "P21")]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda h: book(client, h, speciality="Cataract").status_code, hs))
    assert sorted(res) == [201, 409, 409, 409]

