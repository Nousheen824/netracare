"""Iteration 3: chunking, hybrid search, and the chat pipeline. No key, no network: the LLM is a fake and
the index is a small temporary Chroma folder built from the real documents with fake embeddings."""
import json
import re

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from sqlmodel import Session, select

from app import config, db, llm, rag
from app.models import Appointment, Patient, UrgentCase
from app.routes import CHAT_CHECK_FAILED, EMERGENCY_MESSAGE

from .conftest import fake_reply, login_doctor, login_patient, login_staff

REAL_GET_MODEL = llm.get_model
FLAG = "Got floor cleaner in my eye"  # the fake red-flag check flags anything with "cleaner"


# ------------------------------------------------------------------ fixtures

@pytest.fixture(scope="session")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("chroma")
    chunks = rag.build_index(chroma_dir=folder, embeddings=DeterministicFakeEmbedding(size=64))
    store = rag._store(DeterministicFakeEmbedding(size=64), folder)
    return chunks, rag.Index(store)


@pytest.fixture()
def index(built, monkeypatch):
    monkeypatch.setattr(rag, "get_index", lambda: built[1])
    return built[1]


class Chat:
    """A scripted fake model for the chat chains. Records which step ran, and what it was given."""

    def __init__(self):
        self.calls, self.seen = [], []  # seen: the messages of every agent call
        self.script = []  # the agent's replies, in order
        self.answer = lambda ids, question: {"answer": "Fake answer.", "source_ids": ids[:1], "answered": True}
        self.flag_error = None

    def __call__(self, prompt):
        if isinstance(prompt, list):  # the agent node
            self.calls.append("agent")
            self.seen.append(prompt)
            step = self.script.pop(0) if self.script else "Fake reply."
            return step(prompt) if callable(step) else step
        system, human = (m.content for m in prompt.to_messages())
        if "safety check" in system:
            self.calls.append("redflag")
            if self.flag_error:
                raise self.flag_error
            return fake_reply(prompt)
        if "NetraCare assistant" in system:
            self.calls.append("answer")
            ids = re.findall(r'<chunk id="([^"]+)">', human)
            question = re.search(r"<question>(.*)</question>", human, re.S).group(1)
            reply = self.answer(ids, question)
            return reply if isinstance(reply, str) else json.dumps(reply)
        return fake_reply(prompt)


@pytest.fixture()
def chat(fake_llm, index):
    c = Chat()
    fake_llm(c)
    return c


def say(client, headers, message, thread="t1"):
    return client.post("/chat", json={"message": message, "thread_id": thread}, headers=headers)


def ask(question):
    return rag.answer_question(question).out()


def count(model):
    with Session(db.get_engine()) as s:
        return len(s.exec(select(model)).all())


# ------------------------------------------------------------------ R1 chunking

def test_one_chunk_per_section_with_metadata(built):
    chunks, _ = built
    for f in sorted(config.DOCS_DIR.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        headings = re.findall(r"^## (.+)$", text, re.M)
        mine = [c for c in chunks if c.metadata["source"] == f.name]
        assert {c.metadata["section"] for c in mine} == set(headings)  # every section, nothing else
        assert len(mine) >= len(headings)
    assert 38 <= len(chunks) <= 44
    ids = [c.metadata["chunk_id"] for c in chunks]
    assert len(set(ids)) == len(ids)
    for c in chunks:
        m = c.metadata
        assert m["source"].endswith(".md") and m["section"] and m["chunk_id"].startswith(f"{m['source']}::{m['section']}::")
        assert c.page_content.startswith(f"{m['source']} › {m['section']}\n")  # heading words are searchable


def test_short_section_is_one_chunk_long_section_is_split():
    short = "# T\nintro\n\n## A\nshort text\n\n## B\n" + "word " * 400
    chunks = rag.chunk_document("x.md", short)
    assert [c.metadata["chunk_id"] for c in chunks if c.metadata["section"] == "A"] == ["x.md::A::0"]
    b = [c for c in chunks if c.metadata["section"] == "B"]
    assert len(b) >= 2 and all(c.page_content.startswith("x.md › B\n") for c in b)
    assert all(len(c.page_content) <= 1000 + len("x.md › B\n") for c in b)
    assert not any("intro" in c.page_content for c in chunks)  # text before the first ## is not a chunk


# ------------------------------------------------------------------ R2 search

def test_bm25_ignores_punctuation_and_case():
    assert rag.tokenize("Menon?") == rag.tokenize("menon") == ["menon"]
    assert rag.tokenize("What's HbA1c, Dr. Menon?!") == ["what", "s", "hba1c", "dr", "menon"]


def test_keyword_search_finds_menon_with_or_without_question_mark(index):
    a = [h.doc.metadata["chunk_id"] for h in index.keyword_hits("Menon?")]
    b = [h.doc.metadata["chunk_id"] for h in index.keyword_hits("menon")]
    assert a == b and "doctors.md::Dr. Vikram Menon::0" in a


def test_hba1c_ranks_diabetic_eye_check_first_by_keyword(index):
    top = index.keyword_hits("Should I bring my HbA1c report?")
    assert top[0].doc.metadata["section"] == "Diabetic eye check"
    assert len(index.keyword_hits("Should I bring my HbA1c report?")) <= 4


def test_search_debug_staff_only_and_three_lists(client, index):
    staff = login_staff(client)
    r = client.get("/staff/search-debug", params={"q": "Should I bring my HbA1c report?"}, headers=staff)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"query", "keyword", "vector", "hybrid"}
    assert all(len(body[k]) <= 4 and body[k] for k in ("keyword", "vector", "hybrid"))
    assert all({"source", "section", "score"} <= set(h) for h in body["hybrid"])
    assert body["keyword"][0]["section"] == "Diabetic eye check"
    assert client.get("/staff/search-debug", params={"q": "x"}, headers=login_patient(client, "P17")).status_code == 403
    assert client.get("/staff/search-debug", params={"q": "x"}, headers=login_doctor(client, "D1")).status_code == 403
    assert client.get("/staff/search-debug", params={"q": "x"}).status_code == 401
    assert client.get("/staff/search-debug", params={"q": ""}, headers=staff).status_code == 422


def test_missing_index_never_builds_one(client, monkeypatch, tmp_path, fake_llm):
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "nothing-here")
    rag.reset_index()
    c = Chat()
    fake_llm(c)
    assert ask("What time do you open?") == {"reply": rag.ERROR_MESSAGE, "sources": [], "kind": "error"}
    assert not (tmp_path / "nothing-here").exists()  # the app did not build anything
    assert "answer" not in c.calls
    s = client.get("/staff/search-debug", params={"q": "x"}, headers=login_staff(client))
    assert s.status_code == 503 and "build_index" in s.json()["message"]


# ------------------------------------------------------------------ access and validation

def test_only_patients_can_chat(client, chat):
    assert say(client, login_staff(client), "hi").status_code == 403
    assert say(client, login_doctor(client, "D1"), "hi").status_code == 403
    assert client.post("/chat", json={"message": "hi", "thread_id": "t1"}).status_code == 401
    assert chat.calls == []  # not even the red-flag check ran


def test_chat_input_validation(client, chat):
    p = login_patient(client, "P17")
    assert say(client, p, "x" * 501).status_code == 422
    assert say(client, p, "   ").status_code == 422
    assert say(client, p, "").status_code == 422
    for body in ({"thread_id": "t1"}, {"message": "hi"}, {"thread_id": "a:b", "message": "hi"},
                 {"thread_id": "t1", "message": "hi", "confirm": True}, {"thread_id": "t1", "confirm": "yes"}):
        assert client.post("/chat", json=body, headers=p).status_code == 422, body
    assert chat.calls == []
    assert say(client, p, "x" * 500).status_code == 200


# ------------------------------------------------------------------ red flag first

def test_red_flag_stops_everything_and_saves_a_chat_urgent_case(client, chat):
    p = login_patient(client, "P17")
    assert count(UrgentCase) == 0
    r = say(client, p, FLAG)
    assert r.status_code == 200
    assert r.json() == {"reply": EMERGENCY_MESSAGE, "sources": [], "kind": "emergency", "emergency": True}
    assert EMERGENCY_MESSAGE == ("What you describe needs urgent attention. Please come to the clinic now or go to the "
                                 "nearest emergency department. Our staff have been notified.")
    assert chat.calls == ["redflag"]  # the agent never ran
    with Session(db.get_engine()) as s:
        (case,) = s.exec(select(UrgentCase)).all()
    assert (case.patient_id, case.source, case.reason, case.appointment_id) == ("P17", "chat", FLAG, None)
    listed = client.get("/urgent-cases", headers=login_staff(client)).json()
    assert listed[0]["source"] == "chat" and listed[0]["appointment"] is None


def test_red_flag_booking_cases_stay_marked_booking(client):
    h = login_patient(client, "P17")
    r = client.post("/appointments", headers=h, json={
        "doctor_id": "D1", "speciality": "Cataract", "visit_type": "new", "date": "2026-11-04",
        "start_time": "09:00", "reason": FLAG})
    assert r.status_code == 201
    with Session(db.get_engine()) as s:
        assert [c.source for c in s.exec(select(UrgentCase)).all()] == ["booking"]


@pytest.mark.parametrize("how", ["timeout", "garbage"])
def test_red_flag_check_failure_gives_the_fixed_message(client, chat, how):
    chat.flag_error = TimeoutError("slow") if how == "timeout" else ValueError("not json")
    r = say(client, login_patient(client, "P17"), "What time do you open?")
    assert r.json() == {"reply": CHAT_CHECK_FAILED, "sources": [], "kind": "error"}
    assert CHAT_CHECK_FAILED == ("We couldn't check your message just now. Please try again, or call the clinic "
                                 "if it's urgent.")
    assert chat.calls == ["redflag"] and count(UrgentCase) == 0


def test_missing_key_gives_the_fixed_message_and_no_answer(client, index, monkeypatch):
    monkeypatch.setattr(llm, "get_model", REAL_GET_MODEL)  # the real factory, with every key blank
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    r = say(client, login_patient(client, "P17"), "What time do you open?")
    assert r.json() == {"reply": CHAT_CHECK_FAILED, "sources": [], "kind": "error"}


# ------------------------------------------------------------------ answers, sources, I don't know

def test_answer_with_sources_built_by_code(chat):
    # The model tries to write its own sources into the text; the reply's sources still come from metadata.
    chat.answer = lambda ids, q: {"answer": "Open 9 to 6. Sources: made_up.md > Nothing", "source_ids": ids[:2],
                                  "answered": True}
    r = ask("What time does the clinic open on Saturday?")
    assert r["kind"] == "answer" and r["reply"].startswith("Open 9 to 6")
    chunks = {c.metadata["chunk_id"]: c.metadata for c in rag.get_index().chunks}
    assert 1 <= len(r["sources"]) <= 2
    for s in r["sources"]:
        assert any(m["source"] == s["source"] and m["section"] == s["section"] for m in chunks.values())
    assert chat.calls == ["answer"]
    assert rag.format_sources(r["sources"]).startswith("Sources: ")


@pytest.mark.parametrize("bad", [
    lambda ids, q: {"answer": "Yes.", "source_ids": ids[:1], "answered": False},
    lambda ids, q: {"answer": "Yes.", "source_ids": [], "answered": True},
    lambda ids, q: {"answer": "Yes.", "source_ids": ["procedures.md::Invented::0"], "answered": True},
    lambda ids, q: {"answer": "Yes.", "source_ids": [ids[0], "procedures.md::Invented::0"], "answered": True},
    lambda ids, q: {"answer": "", "source_ids": ids[:1], "answered": True},
], ids=["not-answered", "no-ids", "made-up-id", "one-made-up-id", "empty-answer"])
def test_dont_know_when_code_says_so(chat, bad):
    chat.answer = bad
    assert ask("Is there parking at the clinic?") == {"reply": rag.UNKNOWN_MESSAGE, "sources": [], "kind": "unknown"}
    assert rag.UNKNOWN_MESSAGE == "I don't know. Our clinic documents don't cover that. Please ask Staff at the front desk."


def test_off_topic_gets_a_fixed_reply_with_no_speciality(chat):
    chat.answer = lambda ids, q: {"answer": "", "source_ids": [], "answered": False, "off_topic": True}
    r = ask("I have a skin rash on my arm")
    assert r["kind"] == "unknown" and "only looks after eyes" in r["reply"] and r["sources"] == []


def test_word_limit_retries_once_then_errors(chat):
    long = " ".join(["word"] * 121)
    calls = []

    def answer(ids, q):
        calls.append(1)
        return {"answer": long if len(calls) == 1 else "Short.", "source_ids": ids[:1], "answered": True}
    chat.answer = answer
    assert ask("hi there")["kind"] == "answer"
    assert len(calls) == 2
    chat.answer = lambda ids, q: {"answer": long, "source_ids": ids[:1], "answered": True}
    assert ask("hi there") == {"reply": rag.ERROR_MESSAGE, "sources": [], "kind": "error"}


def test_exactly_120_words_is_fine(chat):
    chat.answer = lambda ids, q: {"answer": " ".join(["w"] * 120), "source_ids": ids[:1], "answered": True}
    assert ask("hi there")["kind"] == "answer"


def test_unreadable_answer_retries_then_errors(chat):
    chat.answer = lambda ids, q: "this is not json"
    r = ask("hi there")
    assert r["kind"] == "error" and r["reply"] == rag.ERROR_MESSAGE
    assert chat.calls.count("answer") == 2


@pytest.mark.parametrize("step", ["answer", "search"])
def test_answer_failures_give_the_error_message(chat, index, monkeypatch, step):
    if step == "answer":
        chat.answer = lambda ids, q: (_ for _ in ()).throw(TimeoutError("slow"))
    else:
        monkeypatch.setattr(index, "search", lambda q: (_ for _ in ()).throw(RuntimeError("db gone")))
    assert ask("What time do you open?") == {"reply": rag.ERROR_MESSAGE, "sources": [], "kind": "error"}
    assert rag.ERROR_MESSAGE == "Sorry, I can't answer just now. Please try again, or ask Staff at the front desk."


def test_document_prompt_has_nothing_from_the_database():
    system = rag.ANSWER_PROMPT.messages[0].prompt.template
    assert "here you only answer from the documents" in system
    assert "Book page" not in system


def test_chatting_alone_saves_nothing(client, chat):
    p = login_patient(client, "P17")
    before = (count(Appointment), count(UrgentCase), count(Patient))
    for msg in ("What time do you open?", "Is there parking?", "My eyes feel sandy"):
        say(client, p, msg)
    assert (count(Appointment), count(UrgentCase), count(Patient)) == before
