import pytest
from sqlmodel import Session, select

from app import db, llm, loader
from app.models import Appointment, Patient, UrgentCase
from app.routes import CHECK_FAILED_MESSAGE, EMERGENCY_MESSAGE

from .conftest import fake_reply, login_doctor, login_patient, login_staff

REAL_GET_MODEL = llm.get_model  # captured before the autouse fake replaces it
FLAG = "Got floor cleaner in my eye"


@pytest.fixture()
def pack2(client):
    engine = db.get_engine()
    loader.load_pack2(engine)
    loader.load_pack2(engine)  # idempotent
    return client


def book(client, h, **kw):
    body = {"doctor_id": "D1", "speciality": "Cataract", "visit_type": "new",
            "date": "2026-11-04", "start_time": "09:00", "reason": "Routine eye test", **kw}
    return client.post("/appointments", json=body, headers=h)


def boom(_prompt):
    raise TimeoutError("slow")


def count(model):
    with Session(db.get_engine()) as s:
        return len(s.exec(select(model)).all())


def test_loader(pack2):
    with Session(db.get_engine()) as s:
        assert len([a for a in s.exec(select(Appointment)).all() if a.appointment_id.startswith("V")]) == 27
        p01 = s.exec(select(Appointment).where(Appointment.patient_id == "P01",
                                               Appointment.appointment_id.startswith("V"))).all()
        assert len(p01) == 3 and all(a.status == "completed" and a.doctor_note and a.reason for a in p01)
        assert {a.doctor_id for a in p01} == {"D1", "D3"}
        assert s.get(Patient, "P03").allergies == "Sulfa drugs"
    loader.load_seed_appointments(db.get_engine())  # seed already there: no duplicate error


def test_seed_still_loads_after_pack2(tmp_path):
    engine = db.make_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    loader.init_db(engine)
    loader.load_pack2(engine)
    loader.load_seed_appointments(engine)
    with Session(engine) as s:
        assert s.get(Appointment, "A102")
    engine.dispose()


def test_p01_retina_follow_up(tmp_path, client):
    engine = db.set_engine(f"sqlite:///{tmp_path / 'app.db'}")
    loader.init_db(engine)
    loader.load_pack2(engine)
    r = book(client, login_patient(client, "P01"), doctor_id="D3", speciality="Retina",
             visit_type="follow_up", date="2026-11-03", start_time="09:00")
    assert r.status_code == 201, r.text
    assert r.json()["appointment_id"] == "A001"  # V ids do not move the A counter


@pytest.mark.parametrize("reason", [None, "", "   ", "x" * 301])
def test_reason_required(client, reason):
    body = {"reason": reason} if reason is not None else {"reason": None}
    r = book(client, login_patient(client, "P17"), **body)
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"


def test_reason_300_after_trim(client):
    assert book(client, login_patient(client, "P17"), reason="  " + "x" * 300 + "  ").status_code == 201


@pytest.mark.parametrize("body", [None, {}, {"doctor_note": "   "}])
def test_note_required_and_saved_note_visibility(client, body):
    p, rao = login_patient(client, "P17"), login_doctor(client, "D1")
    appt_id = book(client, p).json()["appointment_id"]
    url = f"/appointments/{appt_id}/complete"
    r = client.post(url, headers=rao, json=body)
    assert r.status_code == 422 and r.json()["code"] == "NOTE_REQUIRED"
    assert client.post(url, headers=rao, json={"doctor_note": "Secret note"}).status_code == 200
    assert client.get(f"/appointments/{appt_id}", headers=rao).json()["doctor_note"] == "Secret note"
    for h in (p, login_staff(client)):
        assert "doctor_note" not in client.get(f"/appointments/{appt_id}", headers=h).json()
    summary = client.get("/doctor/patients/P17/summary", headers=rao).json()
    assert "Secret note" in [v["note"] for v in summary["visits"]]


@pytest.mark.parametrize("reply", [boom, lambda p: "not json", lambda p: '{"red_flag": true}'])
def test_check_failure_saves_nothing(client, fake_llm, reply):
    h, staff = login_patient(client, "P17"), login_staff(client)
    before = (count(Appointment), count(UrgentCase), count(Patient))
    fake_llm(reply)
    r = book(client, h)
    assert r.status_code == 503 and r.json()["message"] == CHECK_FAILED_MESSAGE
    r = book(client, staff, walk_in_name="New One", walk_in_mobile="9333333333")
    assert r.status_code == 503
    assert (count(Appointment), count(UrgentCase), count(Patient)) == before


def test_missing_key_blocks_booking_but_not_the_rest(client, monkeypatch):
    monkeypatch.setattr(llm, "get_model", REAL_GET_MODEL)
    p = login_patient(client, "P17")
    assert book(client, p).json()["message"] == CHECK_FAILED_MESSAGE
    fact = client.get("/fact-of-the-day", headers=p).json()
    assert fact["fact"] in llm.FALLBACK_FACTS and fact["caveat"] == llm.CAVEAT
    again = client.get("/fact-of-the-day", params={"previous": fact["fact"]}, headers=p).json()
    assert again["fact"] != fact["fact"] and again["fact"] in llm.FALLBACK_FACTS
    rao = login_doctor(client, "D1")
    s = client.get("/doctor/patients/P18/summary", headers=rao).json()
    assert s["summary"] == llm.SUMMARY_UNAVAILABLE and s["visits"]


def test_red_flag_booked(client):
    p, staff, rao = login_patient(client, "P17"), login_staff(client), login_doctor(client, "D1")
    r = book(client, p, reason=FLAG)
    assert r.status_code == 201 and r.json()["emergency"] == EMERGENCY_MESSAGE
    assert list(r.json())[0] == "emergency"
    appt_id = r.json()["appointment_id"]
    cases = client.get("/urgent-cases", headers=staff).json()
    assert cases[0]["category"] == "chemical_or_injury" and cases[0]["appointment_id"] == appt_id
    assert cases[0]["created_at"].startswith("2026-11-02T10:00")
    assert client.get(f"/appointments/{appt_id}", headers=rao).json()["urgent"] is True

    mine = client.get("/appointments", headers=p).json()
    for appt in mine + [client.get(f"/appointments/{appt_id}", headers=p).json(), r.json()]:
        assert not {"doctor_note", "urgent", "category", "why"} & set(appt)

    seen = f"/urgent-cases/{cases[0]['id']}/seen"
    for h in (p, rao):
        assert client.get("/urgent-cases", headers=h).status_code == 403
        assert client.post(seen, headers=h).status_code == 403
    assert client.post(seen, headers=staff).status_code == 200
    assert client.get("/urgent-cases", headers=staff).json() == []


def test_red_flag_refused_keeps_case(client):
    before = count(Appointment)
    r = book(client, login_patient(client, "P17"), reason=FLAG, date="2026-11-05", start_time="10:00")
    assert r.status_code == 409 and r.json()["code"] == "SURGERY_SESSION"
    assert r.json()["emergency"] == EMERGENCY_MESSAGE
    assert count(Appointment) == before and count(UrgentCase) == 1
    cases = client.get("/urgent-cases", headers=login_staff(client)).json()
    assert cases[0]["appointment_id"] is None


def test_reschedule_keeps_reason_and_tag_without_llm(client, fake_llm):
    p = login_patient(client, "P17")
    appt_id = book(client, p, reason=FLAG).json()["appointment_id"]
    fake_llm(boom)
    r = client.post(f"/appointments/{appt_id}/reschedule", headers=p, json={
        "doctor_id": "D1", "speciality": "Cataract", "visit_type": "new", "date": "2026-11-04", "start_time": "11:00"})
    assert r.status_code == 200, r.text
    new = client.get(f"/appointments/{r.json()['appointment_id']}", headers=login_staff(client)).json()
    assert new["reason"] == FLAG and new["urgent"] is True


def test_summary_access(pack2):
    client = pack2
    url = "/doctor/patients/P03/summary"
    for h in (login_patient(client, "P03"), login_staff(client)):
        assert client.get(url, headers=h).status_code == 403
    r = client.get(url, headers=login_doctor(client, "D2"))
    assert r.status_code == 200
    dates = [v["date"] for v in r.json()["visits"]]
    assert dates == sorted(dates, reverse=True) and len(dates) >= 3
    assert client.get("/doctor/patients/P20/summary", headers=login_doctor(client, "D4")).status_code == 403
    assert client.get("/fact-of-the-day", headers=login_doctor(client, "D2")).status_code == 403


def test_summary_input_and_no_visits(client, fake_llm):
    seen = []
    fake_llm(lambda p: seen.append(p.to_messages()[-1].content) or fake_reply(p))
    book(client, login_patient(client, "P20"), speciality="General", reason="Watery eyes")
    r = client.get("/doctor/patients/P20/summary", headers=login_doctor(client, "D1")).json()
    assert r["visits"] == [] and llm.NO_VISITS in r["summary"]
    assert "Watery eyes" in seen[-1] and "Age:" in seen[-1] and "Completed visits: none" in seen[-1]


def test_summary_word_limit_retries_once(fake_llm):
    replies = ["word " * 121, "short summary"]
    fake_llm(lambda p: replies.pop(0))
    assert llm.summarise("x", True) == "short summary"
    fake_llm(lambda p: "word " * 121)
    assert llm.summarise("x", True) == llm.SUMMARY_UNAVAILABLE


def test_fact_retries_when_identical(fake_llm):
    replies = ["Same fact.", "New fact."]
    fake_llm(lambda p: replies.pop(0))
    assert llm.fact_of_the_day("Same fact.") == "New fact."
    fake_llm(boom)
    assert llm.fact_of_the_day("") in llm.FALLBACK_FACTS


def test_fact_pool_serves_instantly_and_never_repeats(fake_llm):
    n = iter(range(1000))
    fake_llm(lambda p: f"Fact number {next(n)}.")
    llm._POOL.clear()
    llm._refill()  # what the background thread runs
    assert len(llm._POOL) == llm.POOL_TARGET
    fake_llm(boom)  # from here any LLM call would fail: a pooled fact needs none
    shown = llm.next_fact("")
    nxt = llm.next_fact(shown)
    assert shown.startswith("Fact number") and nxt.startswith("Fact number") and nxt != shown
    llm._POOL.clear()
    assert llm.next_fact("") in llm.FALLBACK_FACTS  # empty pool + LLM down: still works
