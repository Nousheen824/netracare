r"""Opt-in: play data pack 4's agent_scenarios.csv through POST /chat on the REAL model. Uses quota.
    cd backend && .venv\Scripts\python scripts\run_scenarios.py [--only AS01,AS06] [--delay 20]
Each scenario gets a fresh temporary database and the fixed clock; netracare.db is not touched.
It checks expected_result and whether the database changed; read the printed replies for must_say."""
import argparse
import csv
import os
import sys
import tempfile
import time
import uuid
import warnings
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
warnings.filterwarnings("ignore")
os.environ["CLINIC_NOW"] = "2026-11-02 10:00"

from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import agent, config, db, llm, loader  # noqa: E402  (loads .env)
from app.main import app  # noqa: E402
from app.models import Appointment, ApprovalRequest, UrgentCase  # noqa: E402

DEFAULT_CSV = BACKEND.parent.parent / "iteration_4" / "data-pack-04" / "agent_scenarios.csv"


def snapshot():
    with Session(db.get_engine()) as s:
        appts = {a.appointment_id: (a.status, a.doctor_id, a.speciality, a.visit_type, a.date, a.start_time)
                 for a in s.exec(select(Appointment)).all()}
        return appts, len(s.exec(select(ApprovalRequest)).all()), len(s.exec(select(UrgentCase)).all())


def outcome(before, after, replies, tools_used):
    (a0, req0, urgent0), (a1, req1, urgent1) = before, after
    new = [v for k, v in a1.items() if k not in a0]
    cancelled = [k for k, v in a1.items() if k in a0 and a0[k][0] == "booked" and v[0] == "cancelled"]
    if urgent1 > urgent0 and not new:
        return "emergency", new
    if req1 > req0:
        return "to_staff", new
    if new:
        return ("rescheduled" if cancelled else "booked"), new
    if cancelled:
        return "cancelled", new
    if any(r["kind"] == "unknown" for r in replies):
        return "idk", new
    return "no_change/answered", new


def play(client, row, patients):
    p = patients[row["patient_id"]]
    token = client.post("/login", json={"role": "patient", "mobile": p["mobile"], "name": p["name"]}).json()["token"]
    headers, thread, replies, waiting = {"Authorization": f"Bearer {token}"}, uuid.uuid4().hex, [], False
    for turn in row["turns"].split(" || "):
        if turn in ("[confirm]", "[decline]"):
            if not waiting:
                continue
            body = {"thread_id": thread, "confirm": turn == "[confirm]"}
        else:
            body = {"thread_id": thread, "message": turn}
        r = client.post("/chat", json=body, headers=headers).json()
        replies.append(r)
        waiting = bool(r.get("pending_action"))
        print(f"   > {turn}")
        print(f"   < {r.get('reply')}")
        if waiting:
            print(f"   [card] {r['pending_action']}")
    state = agent.GRAPH.get_state({"configurable": {"thread_id": f"{row['patient_id']}:{thread}"}})
    used = [c["name"] for m in state.values.get("messages", []) for c in getattr(m, "tool_calls", [])]
    return replies, used


def count_requests() -> list:
    """Count the model requests this run makes (retries not included)."""
    calls = []

    class Counter(BaseCallbackHandler):
        def on_chat_model_start(self, *args, **kwargs):
            calls.append(1)

    real, counter = llm.get_model, Counter()

    def counted(temperature):
        model = real(temperature)
        model.callbacks = [counter]
        return model

    llm.get_model = counted
    return calls


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    ap.add_argument("--only", default="", help="comma-separated scenario IDs")
    ap.add_argument("--all", action="store_true", help="run all 24: about a whole day's free Groq requests")
    ap.add_argument("--delay", type=float, default=20, help="seconds between scenarios (rate limits)")
    a = ap.parse_args()
    wanted = set(filter(None, a.only.split(",")))
    if not wanted and not a.all:
        ap.error("name the scenarios with --only (about 4 requests each), or pass --all")
    calls = count_requests()
    rows = [r for r in csv.DictReader(open(a.csv, encoding="utf-8-sig")) if not wanted or r["scenario_id"] in wanted]
    patients = {r["patient_id"]: r for r in csv.DictReader(open(config.DATA_DIR / "patients.csv", encoding="utf-8"))}
    summary = []
    with tempfile.TemporaryDirectory() as tmp:
        for row in rows:
            engine = db.set_engine(f"sqlite:///{Path(tmp) / (row['scenario_id'] + '.db')}")
            loader.init_db(engine)
            loader.load_seed_appointments(engine)
            loader.load_pack2(engine)
            print(f"\n=== {row['scenario_id']} {row['patient_name']} (expect {row['expected_result']}) ===")
            before = snapshot()
            replies, used = play(TestClient(app), row, patients)
            got, new = outcome(before, snapshot(), replies, used)
            expected = row["expected_result"]
            ok = got == expected or (got == "no_change/answered" and expected in ("no_change", "answered"))
            errors = [r["reply"] for r in replies if r.get("kind") == "error"]
            ok = ok and not errors
            wanted_row = row["expected_appointment"]
            if ok and expected in ("booked", "rescheduled"):
                made = [f"{d} {s} {v} {day} {t}" for _, d, s, v, day, t in new]
                ok = any(all(part in m for part in wanted_row.split("; ")[-1].split(" or ")[-1].split()[1:])
                         for m in made)
            line = f"{row['scenario_id']} {'PASS' if ok else 'MISS'} got={got} tools={used}"
            print(f"   {line}\n   must say: {row['must_say']}")
            summary.append(line)
            engine.dispose()
            time.sleep(a.delay)
    print("\n=== SUMMARY ===\n" + "\n".join(summary))
    print(f"\n{sum(' PASS ' in s for s in summary)}/{len(summary)} passed, {len(calls)} model requests")


if __name__ == "__main__":
    main()
