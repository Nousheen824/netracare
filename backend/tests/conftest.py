import csv
import json
import shutil

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app import config, db, llm, loader, red_flags, routes

NOW = "2026-11-02 10:00"  # a Monday


class FakeModel(RunnableLambda):
    def bind_tools(self, tools, **kwargs):
        return self


def _as_message(out):
    return out if isinstance(out, AIMessage) else AIMessage(content=out)


def fake_reply(prompt) -> str:
    """Stands in for the model: no key, no network."""
    system, human = (m.content for m in prompt.to_messages())
    if "safety check" in system:
        flag = "cleaner" in human.lower()
        return json.dumps({"red_flag": flag, "category": "chemical_or_injury" if flag else "none", "why": "fake"})
    if "Fact of the Day" in system:
        return "Eyes are interesting."
    return "Fake summary of the record."


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    """Returns a setter so a test can swap in a different fake reply function."""
    monkeypatch.setenv("GEMINI_API_KEY", " ")  # never the real key in tests
    monkeypatch.setenv("GROQ_API_KEY", " ")
    red_flags.forget()  # caches must not carry one test's verdicts into the next
    llm._POOL.clear()
    routes._SUMMARIES.clear()

    def use(reply):
        monkeypatch.setattr(llm, "get_model", lambda _t: FakeModel(lambda p: _as_message(reply(p))))
    use(fake_reply)
    return use


@pytest.fixture(scope="session")
def seed_db(tmp_path_factory):
    """Build the seeded DB once; each test gets its own fresh copy."""
    path = tmp_path_factory.mktemp("seed") / "seed.db"
    engine = db.make_engine(f"sqlite:///{path}")
    loader.init_db(engine)
    loader.load_seed_appointments(engine)
    engine.dispose()
    return path


@pytest.fixture()
def client(seed_db, tmp_path, monkeypatch):
    monkeypatch.setenv("CLINIC_NOW", NOW)
    copy = tmp_path / "test.db"
    shutil.copy(seed_db, copy)
    engine = db.set_engine(f"sqlite:///{copy}")
    from app.main import app
    yield TestClient(app)  # no `with`: skip lifespan, DB already prepared
    engine.dispose()


PATIENTS = {r["patient_id"]: r for r in csv.DictReader(open(config.DATA_DIR / "patients.csv", encoding="utf-8"))}


def login_patient(client, pid):
    p = PATIENTS[pid]
    r = client.post("/login", json={"role": "patient", "mobile": p["mobile"], "name": p["name"]})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def login_staff(client):
    r = client.post("/login", json={"role": "staff", "name": "Reception"})
    return {"Authorization": "Bearer " + r.json()["token"]}


def login_doctor(client, did):
    r = client.post("/login", json={"role": "doctor", "doctor_id": did})
    return {"Authorization": "Bearer " + r.json()["token"]}
