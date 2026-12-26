"""Runs every case in data/stretch/rule_tests.csv through the real API."""
import csv

import pytest

from app import config

from .conftest import login_patient, login_staff

CASES = list(csv.DictReader(open(config.DATA_DIR / "stretch" / "rule_tests.csv", encoding="utf-8")))


def _body(c):
    return {"doctor_id": c["doctor_id"], "speciality": c["speciality"], "visit_type": c["visit_type"],
            "date": c["date"], "start_time": c["start_time"], "reason": "Routine check"}


@pytest.mark.parametrize("c", CASES, ids=[c["test_id"] for c in CASES])
def test_rule_case(client, c):
    action = c["action"]
    if c["role"] == "staff":
        h = login_staff(client)
    else:
        h = login_patient(client, c["acting_patient_id"])

    if action == "book":
        body = _body(c)
        if c["role"] == "staff":
            body["patient_id"] = c["acting_patient_id"]
        r = client.post("/appointments", json=body, headers=h)
        ok_status = 201
    elif action == "cancel":
        r = client.post(f"/appointments/{c['appointment_id']}/cancel", headers=h)
        ok_status = 200
    else:
        r = client.post(f"/appointments/{c['appointment_id']}/reschedule", json=_body(c), headers=h)
        ok_status = 200

    if c["expected"] == "allowed":
        assert r.status_code == ok_status, r.text
        return
    if c["expected"] == "to_staff":  # accepted for Staff to decide, nothing changed yet
        assert r.status_code == 202 and r.json()["result"] == "to_staff", r.text
    else:
        assert r.status_code in (403, 409), r.text
    assert r.json()["code"] == c["reason_code"], r.json()
    if action == "reschedule":  # refused reschedule keeps the original
        mine = client.get("/appointments", headers=h).json()
        assert next(a for a in mine if a["appointment_id"] == c["appointment_id"])["status"] == "booked"
