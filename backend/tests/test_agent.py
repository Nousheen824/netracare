"""Iteration 4, R3 to R6: the agent graph. The model is scripted; rules, tools, database and graph are real.
Seed clock is Monday 2026-11-02 10:00."""
import json
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from sqlmodel import Session, select

from app import agent, db, rag
from app.models import Appointment, UrgentCase
from app.services import EMERGENCY_MESSAGE

from .conftest import login_patient
from .test_iter3 import FLAG, built, chat, index  # noqa: F401  (fixtures: fake model and small index)

BOOK = {"doctor_id": "D3", "speciality": "Retina", "visit_type": "new", "date": "2026-11-06",
        "start_time": "09:00", "reason": "Retina check"}


def call(name, **args):
    return AIMessage("", tool_calls=[{"id": uuid.uuid4().hex, "name": name, "args": args}])


@pytest.fixture()
def thread():
    return uuid.uuid4().hex  # the graph's memory outlives a test


@pytest.fixture()
def talk(client, chat, thread):
    headers = login_patient(client, "P20")

    def post(message=None, confirm=None, who=headers):
        body = {"thread_id": thread}
        body.update({"message": message} if message is not None else {"confirm": confirm})
        r = client.post("/chat", json=body, headers=who)
        assert r.status_code == 200, r.text
        return r.json()
    return post


def booked(patient="P20"):
    with Session(db.get_engine()) as s:
        return [(a.doctor_id, a.date, a.start_time) for a in s.exec(select(Appointment).where(
            Appointment.patient_id == patient, Appointment.status == "booked")).all()]


def results(chat):
    """Tool results the model was given, in order, from its latest call."""
    return [json.loads(m.content) for m in chat.seen[-1] if isinstance(m, ToolMessage)]


def test_nothing_is_booked_until_confirm(talk, chat):
    chat.script = [call("book_appointment", **BOOK), "Booked."]
    r = talk("Book the retina slot on Friday at 9. Reason: retina check")
    assert r["pending_action"].startswith("Book Dr.") and "Fri 6 Nov, 9:00 AM (20 min)?" in r["pending_action"]
    assert booked() == []
    r = talk(confirm=True)
    assert r["reply"] == (f"Your Retina new consultation with {r['reply'].split(' with ')[1]}")
    assert "is booked for Friday 6 November, 9:00 AM (20 minutes)." in r["reply"] and "pending_action" not in r
    assert booked() == [("D3", "2026-11-06", "09:00")]
    assert talk(confirm=True)["reply"] == agent.NOTHING_PENDING  # a second click does nothing
    assert len(booked()) == 1


def test_the_note_is_shown_with_the_card(talk, chat):
    note = "Dr. Shah is not in on Saturdays, so this is Friday."
    chat.script = [call("book_appointment", **BOOK, note=note)]
    r = talk("Saturday please")
    assert r["reply"] == note and r["pending_action"]


def test_no_changes_nothing_and_the_model_cannot_carry_on(talk, chat):
    chat.script = [call("book_appointment", **BOOK), call("book_appointment", **BOOK)]
    talk("book it")
    r = talk(confirm=False)
    assert r["reply"] == agent.DECLINED_REPLY and "pending_action" not in r
    assert booked() == [] and chat.calls.count("agent") == 1  # No costs no model request


def test_typing_while_a_card_waits_counts_as_no(talk, chat):
    chat.script = [call("book_appointment", **BOOK), "Sure, what else?"]
    talk("book it")
    r = talk("actually, never mind")
    assert r["reply"] == "Sure, what else?" and booked() == []
    seen = chat.seen[-1]
    assert [type(m) for m in seen[-3:]] == [AIMessage, ToolMessage, HumanMessage]
    assert talk(confirm=True)["reply"] == agent.NOTHING_PENDING and booked() == []


@pytest.mark.parametrize("problem", ["flag", "check"])
def test_red_flag_or_failed_check_while_a_card_waits(talk, chat, problem):
    chat.script = [call("book_appointment", **BOOK)]
    talk("book it")
    if problem == "check":
        chat.flag_error = TimeoutError()
        assert talk("hello")["reply"] == agent.CHAT_CHECK_FAILED
        chat.flag_error = None
    else:
        assert talk(FLAG)["reply"] == EMERGENCY_MESSAGE
    assert talk(confirm=True)["reply"] == agent.NOTHING_PENDING and booked() == []


def test_urgent_booking_reason_stops_the_turn(talk, chat):
    chat.script = [call("book_appointment", **{**BOOK, "reason": "floor cleaner in my eye"}), "never said"]
    talk("book it")
    r = talk(confirm=True)
    assert r["kind"] == "emergency" and r["reply"] == EMERGENCY_MESSAGE
    assert booked() == [] and chat.calls.count("agent") == 1
    with Session(db.get_engine()) as s:
        assert [c.source for c in s.exec(select(UrgentCase)).all()] == ["chat"]


def test_refusal_reaches_the_model_with_its_code(talk, chat):
    chat.script = [call("book_appointment", **{**BOOK, "date": "2026-11-07"}), "He is off on Saturdays."]
    talk("book Saturday")
    assert talk(confirm=True)["reply"] == "He is off on Saturdays."
    assert results(chat)[-1]["reason_code"] == "DOCTOR_OFF" and booked() == []


def test_someone_elses_appointment_gets_no_card(talk, chat):
    chat.script = [call("cancel_appointment", appointment_id="A105"), "I can only act on your own appointments."]
    r = talk("Cancel appointment A105")
    assert "pending_action" not in r and booked("P05") == [("D2", "2026-11-04", "10:00")]
    assert results(chat)[-1]["reason_code"] == "NOT_YOUR_APPOINTMENT"


def test_another_patient_cannot_use_the_thread(talk, client, chat):
    chat.script = [call("book_appointment", **BOOK)]
    talk("book it")
    other = login_patient(client, "P17")
    assert talk(confirm=True, who=other)["reply"] == agent.NOTHING_PENDING and booked() == []


def test_only_one_action_per_reply(talk, chat):
    two = AIMessage("", tool_calls=[{"id": "a", "name": "book_appointment", "args": BOOK},
                                    {"id": "b", "name": "book_appointment", "args": {**BOOK, "start_time": "10:00"}}])
    chat.script = [two, "Done."]
    talk("book both")
    assert "pending_action" not in talk(confirm=True) and len(booked()) == 1


def test_fee_answer_and_card_together_with_sources(talk, chat):
    chat.answer = lambda ids, q: {"answer": "A new consultation is 800.", "source_ids": ids[:1], "answered": True}
    both = AIMessage("", tool_calls=[{"id": "d", "name": "search_clinic_docs", "args": {"question": "fee?"}},
                                     {"id": "b", "name": "book_appointment", "args": BOOK}])
    chat.script = [both, call("book_appointment", **BOOK), "Booked."]
    r = talk("How much, and book me Friday 9am. Reason: check")
    assert r["reply"] == "A new consultation is 800." and r["sources"] and r["pending_action"]
    r = talk(confirm=True)
    assert "is booked for" in r["reply"] and r["sources"] == []


def test_i_dont_know_is_passed_on_word_for_word(talk, chat):
    chat.answer = lambda ids, q: {"answer": "", "source_ids": [], "answered": False}
    chat.script = [call("search_clinic_docs", question="Is there parking?"), "Sorry, not sure!"]
    r = talk("Is there parking at the clinic?")
    assert r == {"reply": rag.UNKNOWN_MESSAGE, "kind": "unknown", "sources": []}


def test_the_models_own_sources_line_is_removed(talk, chat):
    chat.script = [call("search_clinic_docs", question="timings?"), "Open 9 to 6.\nSources: made_up.md"]
    r = talk("When do you open?")
    assert r["reply"] == "Open 9 to 6." and r["sources"]


def test_step_limit(talk, chat):
    chat.script = [call("list_doctors") for _ in range(20)]
    r = talk("loop")
    assert r["reply"] == agent.STEP_LIMIT_MESSAGE and r["kind"] == "error"
    chat.script = ["Hello again."]
    assert talk("hi")["reply"] == "Hello again."  # the chat still works afterwards


def test_requests_per_action(talk, chat):
    """Groq's free plan allows 100 requests a day, so each one is counted here."""
    chat.script = [call("find_slots", visit_type="new", speciality="Retina", date_from="2026-11-06"),
                   call("book_appointment", **BOOK)]
    talk("Book a retina visit Friday 9am. Reason: retina check")
    assert chat.calls == ["redflag", "agent", "agent"]
    talk(confirm=True)  # the reason is the patient's own words, already checked; code words the result
    assert chat.calls == ["redflag", "agent", "agent"] and len(booked()) == 1


def test_a_reworded_reason_is_checked_again(talk, chat):
    chat.script = [call("book_appointment", **{**BOOK, "reason": "Something the patient never typed"})]
    talk("book it")
    talk(confirm=True)
    assert chat.calls.count("redflag") == 2


def test_a_lone_clinic_question_costs_one_agent_request(talk, chat):
    chat.answer = lambda ids, q: {"answer": "Open 9 to 6.", "source_ids": ids[:1], "answered": True}
    chat.script = [call("search_clinic_docs", question="timings?", only_question=True)]
    r = talk("When do you open?")
    assert r["reply"] == "Open 9 to 6." and r["sources"]
    assert chat.calls == ["redflag", "agent", "answer"]


def test_model_failing_while_explaining_a_refusal_still_reports_it(talk, chat):
    def broken(_):
        raise TimeoutError("slow")
    chat.script = [call("book_appointment", **{**BOOK, "date": "2026-11-07"}), broken]
    talk("book Saturday")
    r = talk(confirm=True)
    assert "is not at the clinic" in r["reply"] and rag.ERROR_MESSAGE in r["reply"] and booked() == []


def test_memory_keeps_the_conversation_and_a_new_thread_is_empty(talk, client, chat):
    talk("My name for this chat is zebra")
    talk("again")
    assert any("zebra" in m.content for m in chat.seen[-1] if isinstance(m, HumanMessage))
    headers = login_patient(client, "P20")
    client.post("/chat", json={"thread_id": "fresh" + uuid.uuid4().hex, "message": "hi"}, headers=headers)
    assert [m.content for m in chat.seen[-1][1:]] == ["hi"]


def test_only_the_last_20_messages_are_sent(talk, chat):
    for n in range(15):
        talk(f"message {n}")
    seen = chat.seen[-1][1:]
    assert len(seen) <= 20 and isinstance(seen[0], HumanMessage) and seen[-1].content == "message 14"


def test_prompt_has_the_calendar_and_appointments_but_no_notes(client, chat):
    client.post("/chat", json={"thread_id": uuid.uuid4().hex, "message": "hi"},
                headers=login_patient(client, "P01"))
    system = chat.seen[-1][0]
    assert isinstance(system, SystemMessage)
    text = system.content
    assert "Monday 2026-11-02 10:00" in text and "2026-11-09 Monday holiday" in text
    assert "2026-12-02 Wednesday open" in text and "2026-12-03" not in text
    assert "A101: 2026-11-03 09:00" in text and "Asha Verma" in text and "A105" not in text
    assert "allerg" not in text.lower()
