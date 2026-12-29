"""The patient chat agent (LangGraph).

    START -> red_flag --flag or check failed--> END
                 |
                 v
              agent <------- tools --urgent booking reason--> emergency -> END
                 |-- tool calls --^        (action tools pause here for Confirm / No)
                 v
                END      (tools -> report -> END when code can word the outcome itself)

The model chooses tools and words the reply. Code does the rest: the red-flag check, which patient
is acting, the confirmation card, the Sources line and what happens on failure. rules.py decides
whether anything is allowed (through tools.py and services.py)."""
import json
import logging
import re
import threading
from datetime import date, timedelta

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.types import Command
from sqlmodel import Session, select

from . import clock, llm, rag, red_flags, rules
from .db import get_engine
from .models import Appointment, Doctor, Holiday, Patient, UrgentCase
from .services import EMERGENCY_MESSAGE
from .tools import ACTION_TOOLS, TOOLS, list_doctors

log = logging.getLogger("netracare.agent")

CHAT_CHECK_FAILED = ("We couldn't check your message just now. Please try again, or call the clinic if "
                     "it's urgent.")
STEP_LIMIT_MESSAGE = "Sorry, I can't finish that just now. Please try again, or ask Staff at the front desk."
NOTHING_PENDING = "There is nothing waiting to be confirmed. Please type what you would like to do."
DECLINED_REPLY = "Okay, I haven't changed anything. What would you like instead?"
STEP_LIMIT = 16       # graph steps in one turn: the red-flag node plus about 7 tool rounds
HISTORY_MAX = 20      # messages sent to the model

_ACTION_NAMES = {t.name for t in ACTION_TOOLS}

PROMPT = """You are the NetraCare assistant in the patient chat of NetraCare Eye Clinic (a fictional clinic).
You answer questions about the clinic and find, book, cancel and move this patient's appointments.
Reply in short, plain, friendly English with no markdown. Write dates like "Friday 6 November, 9:00 AM".

NOW: {now}

CALENDAR (use it for every date; never work a date out yourself)
{calendar}

DOCTORS (already listed here, so do not call list_doctors)
{doctors}

THE PATIENT
{patient}

UPCOMING APPOINTMENTS
{upcoming}

PAST VISITS (newest first)
{past}

RULES
- Use as few tool calls as you can. Clinic questions (policy, fees, timings, doctors, procedures, anything else about NetraCare): call search_clinic_docs once with a standalone English question and pass its answer on faithfully. Never answer these from memory and never write sources. If it says "I don't know...", repeat that sentence word for word.
- Find free times with find_slots before offering or booking any. Never offer a time you have not seen in its result. If the patient asks for the earliest time, take the first one. To find the earliest day, search all the days at once with date_from and date_to, starting from the first day that fits; do not try one day at a time.
- You need the reason for the visit before booking a new appointment. Ask for it if the patient has not given it; use their words. Moving or cancelling needs no reason.
- As soon as you have what you need, call book_appointment, cancel_appointment or reschedule_appointment. The app then shows the patient a Confirm card, so never ask "shall I book it?" in text.
- If what you propose differs from what was asked (another day or time, the doctor is off, a holiday, lunch), fill the note argument with one short sentence saying why. It is shown above the card, before anything has happened, so never say in it that something was booked or moved. Otherwise leave note empty.
- If the patient typed instead of pressing Confirm and their message agrees (such as "yes"), call the same action again with exactly the same details.
- Call one action tool at a time, and never say something was booked, changed or cancelled unless the tool result says so.
- Pick the speciality before looking for slots. A patient under 16 always books Paediatric (Dr. Vikram Menon), whatever the problem. If a patient describes a problem instead of naming a speciality: {routing}
- A follow-up is with the doctor who saw the patient last in that speciality (see PAST VISITS). With no past visit in it, it is a new consultation (20 minutes): say so and ask if that is all right. Otherwise book a new consultation.
- The patient can have one booking per speciality. If they ask to BOOK and one in that speciality is listed under UPCOMING APPOINTMENTS, call no action tool: say its date, time and doctor, ask whether they want to move it, and wait for the answer.
- To change an appointment use reschedule_appointment, not cancel and book, and pass replacing_appointment_id to find_slots. "Actually, make it the afternoon" means move the appointment just discussed.
- When asked what appointments they have, call my_appointments.
- A refused result: explain the reason in plain words and offer free times, or say clearly that nothing is free in the next 30 days.
- A to_staff result: the request has gone to Staff and the appointment stays booked until they approve it.
- You can only see and change this patient's own appointments. Say so if asked about any other.
- Never name a condition the patient might have, never suggest a treatment or medicine, and do not help with anything outside NetraCare."""


# ------------------------------------------------------------------ the system prompt

def _calendar(db: Session) -> str:
    today = clock.now().date()
    holidays = {h.date: h.name for h in db.exec(select(Holiday)).all()}
    lines = []
    for n in range(31):
        day = today + timedelta(days=n)
        state = ("closed (Sunday)" if day.weekday() == 6 else
                 f"holiday ({holidays[day.isoformat()]})" if day.isoformat() in holidays else "open")
        lines.append(f"{day.isoformat()} {day:%A} {state}")
    return "\n".join(lines)


def system_prompt(patient_id: str) -> str:
    """Built from the database for every model call. No doctor notes and no health profile."""
    now = clock.now()
    # Read first, in its own session: a second session inside the one below would wait on its lock.
    doctors = "\n".join(f"- {d['doctor_id']} {d['name']}: {', '.join(d['specialities'])}; "
                         f"OPD {', '.join(d['opd'])}" for d in list_doctors.func())
    with Session(get_engine()) as db:
        p = db.get(Patient, patient_id)
        names = {d.doctor_id: d.name for d in db.exec(select(Doctor)).all()}
        rows = db.exec(select(Appointment).where(Appointment.patient_id == patient_id)
                       .order_by(Appointment.date, Appointment.start_time)).all()

        def line(a: Appointment) -> str:
            return (f"{a.date} {a.start_time}, {names[a.doctor_id]} ({a.doctor_id}), {a.speciality}, "
                    f"{a.visit_type}")

        upcoming = [f"- {a.appointment_id}: {line(a)}" for a in rows
                    if a.status == "booked" and a.date >= now.date().isoformat()]
        past = [f"- {line(a)}" for a in reversed(rows) if a.status == "completed"]
        age = f"age {now.year - p.year_of_birth}" if p.year_of_birth else "age not recorded"
        return PROMPT.format(now=f"{now:%A %Y-%m-%d %H:%M}", calendar=_calendar(db), doctors=doctors,
                             patient=f"{p.name}, {age}", upcoming="\n".join(upcoming) or "none",
                             past="\n".join(past) or "none", routing=rag.ROUTING_RULE)


# ------------------------------------------------------------------ small helpers

def _text(message) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b if isinstance(b, str) else b.get("text", "") for b in content)


def _result(message: ToolMessage) -> dict:
    """A tool's structured result, or {} if the tool failed with a plain error text."""
    try:
        out = json.loads(_text(message))
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _shorten_old(messages: list) -> list:
    """Long tool results from earlier turns are dropped: they cost tokens on every later call."""
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    note = json.dumps({"note": "Earlier result removed. Call the tool again if you need it."})
    return [ToolMessage(note, tool_call_id=m.tool_call_id, name=m.name)
            if i < last_human and isinstance(m, ToolMessage) and len(_text(m)) > 300 else m
            for i, m in enumerate(messages)]


def recent(messages: list) -> list:
    """The last HISTORY_MAX messages, starting at a patient message so that a tool result is never
    separated from the call that asked for it."""
    if len(messages) <= HISTORY_MAX:
        return messages
    humans = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    start = next((i for i in humans if i >= len(messages) - HISTORY_MAX), humans[-1])
    return messages[start:]


def _unanswered(messages: list) -> list[ToolMessage]:
    """A tool call still waiting (the patient typed instead of pressing Confirm, or a turn broke off)
    gets a 'not done' result, so the conversation stays valid."""
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [ToolMessage(json.dumps({"result": "declined", "message": "Not confirmed. Nothing changed."}),
                        tool_call_id=c["id"], name=c["name"])
            for m in messages if isinstance(m, AIMessage) for c in m.tool_calls if c["id"] not in answered]


# ------------------------------------------------------------------ nodes

class State(MessagesState):
    outcome: str  # "" | emergency | check_failed


def red_flag_node(state: State, config: RunnableConfig) -> dict:
    """Every typed message is checked before the model sees it."""
    message = state["messages"][-1]
    try:
        flag = red_flags.check_red_flags(_text(message))
    except Exception as e:  # includes a missing key: never answer or act unchecked
        log.warning("chat: red-flag check failed (%s)", type(e).__name__)
        return {"outcome": "check_failed", "messages": [RemoveMessage(id=message.id)]}
    if not flag.red_flag:
        red_flags.remember_passed(config["configurable"]["patient_id"], _text(message))
        return {"outcome": ""}
    with Session(get_engine()) as db:
        db.add(UrgentCase(patient_id=config["configurable"]["patient_id"], reason=_text(message),
                          category=flag.category, why=flag.why, source="chat"))
        db.commit()
    return {"outcome": "emergency", "messages": [AIMessage(EMERGENCY_MESSAGE)]}


def agent_node(state: State, config: RunnableConfig) -> dict:
    history = _shorten_old(recent(state["messages"]))
    model = llm.get_model(0.0).bind_tools(TOOLS)
    system = SystemMessage(system_prompt(config["configurable"]["patient_id"]))
    reply = model.invoke([system, *history])
    calls = reply.tool_calls
    if len(calls) > 1 and any(c["name"] in _ACTION_NAMES for c in calls):
        # One change at a time, so one card at a time: look things up first, act in a later step.
        lookups = [c for c in calls if c["name"] not in _ACTION_NAMES]
        reply = AIMessage(_text(reply), tool_calls=lookups or calls[:1], id=reply.id)
    return {"messages": [reply]}


def _this_step(messages: list) -> tuple[list, list]:
    """The last reply's tool calls and their results."""
    i = max(i for i, m in enumerate(messages) if isinstance(m, AIMessage))
    return messages[i].tool_calls, messages[i + 1:]


def report_node(state: State) -> dict:
    """Code words the outcomes that need no judgement, which saves a model request each time."""
    _, done = _this_step(state["messages"])
    actions = [_result(m) for m in done if m.name in _ACTION_NAMES]
    if not actions:  # only a clinic question: the documents' answer is the reply
        text = "\n\n".join(dict.fromkeys(_result(m)["answer"] for m in done))
    elif actions[0]["result"] == "declined":
        text = DECLINED_REPLY
    else:
        text = _done_line(actions[0])
    return {"messages": [AIMessage(text)]}


def emergency_node(state: State) -> dict:
    return {"outcome": "emergency", "messages": [AIMessage(EMERGENCY_MESSAGE)]}


def _after_red_flag(state: State) -> str:
    return END if state.get("outcome") else "agent"


def _after_tools(state: State) -> str:
    calls, done = _this_step(state["messages"])
    results = [_result(m) for m in done]
    if any(r.get("result") == "emergency" for r in results):
        return "emergency"
    if any(m.name in _ACTION_NAMES and r.get("result") in ("booked", "rescheduled", "cancelled", "to_staff",
                                                          "declined") for m, r in zip(done, results)):
        return "report"
    if calls and all(c["name"] == "search_clinic_docs" and c["args"].get("only_question") for c in calls) \
            and all("answer" in r for r in results):
        return "report"
    return "agent"  # more to think about: slots to offer, a refusal to explain, a second request


def build_graph():
    g = StateGraph(State)
    g.add_node("red_flag", red_flag_node)
    g.add_node("agent", agent_node)
    g.add_node("tools", ToolNode(TOOLS))
    g.add_node("emergency", emergency_node)
    g.add_node("report", report_node)
    g.add_edge(START, "red_flag")
    g.add_conditional_edges("red_flag", _after_red_flag, ["agent", END])
    g.add_conditional_edges("agent", tools_condition)
    g.add_conditional_edges("tools", _after_tools, ["agent", "emergency", "report"])
    g.add_edge("report", END)
    g.add_edge("emergency", END)
    # The conversation is kept in memory only: it is gone when the server restarts.
    return g.compile(checkpointer=InMemorySaver())


GRAPH = build_graph()


# ------------------------------------------------------------------ one turn of the chat

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(key: str) -> threading.Lock:
    """One turn at a time per chat, so a double-click on Confirm cannot act twice."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def _response(reply: str, kind: str = "answer", sources=(), **extra) -> dict:
    return {"reply": reply, "kind": kind, "sources": list(sources), **extra}


def _done_line(result: dict) -> str:
    """What actually happened, in code's words."""
    state = result.get("result")
    if state in ("to_staff", "refused"):
        return result.get("message", "")
    if state not in ("booked", "rescheduled", "cancelled"):
        return ""
    visit = "follow-up" if result["visit_type"] == "follow_up" else "new consultation"
    day = date.fromisoformat(result["date"])
    hour, minute = divmod(rules.to_min(result["start_time"]), 60)
    when = (f"{result['weekday']} {day.day} {day:%B}, {(hour - 1) % 12 + 1}:{minute:02d} "
            f"{'AM' if hour < 12 else 'PM'}")
    what = f"{result['speciality']} {visit} with {result['doctor_name']}"
    if state == "cancelled":
        return f"Your {what} on {when} is cancelled."
    moved = "is now on" if state == "rescheduled" else "is booked for"
    return f"Your {what} {moved} {when} ({rules.duration(result['visit_type'])} minutes)."


def _failure(message: str, config: dict, seen: set) -> dict:
    """The turn broke off. If a change was already made, the patient must still be told."""
    done = [_done_line(_result(m)) for m in GRAPH.get_state(config).values.get("messages", [])
            if m.id not in seen and isinstance(m, ToolMessage) and m.name in _ACTION_NAMES]
    return _response(" ".join([*filter(None, done), message]), "error")


def _compose(state: dict, new: list) -> dict:
    """Turn the graph's state into the reply. Sources come from the document tool's results, never
    from the model's text."""
    if state.get("outcome") == "check_failed":
        return _response(CHAT_CHECK_FAILED, "error")
    if state.get("outcome") == "emergency":
        return _response(EMERGENCY_MESSAGE, "emergency", emergency=True)
    tool_messages = [m for m in new if isinstance(m, ToolMessage)]
    docs = [r for m in tool_messages if m.name == "search_clinic_docs" and (r := _result(m))]
    sources = []
    for d in docs:
        sources += [s for s in d["sources"] if s not in sources]
    kind = "unknown" if docs and not sources else "answer"
    waiting = state.get("__interrupt__")
    if waiting:  # anything the documents answered is shown together with the card
        notes = [str(c["args"].get("note") or "").strip() for c in state["messages"][-1].tool_calls]
        above = "\n\n".join(filter(None, dict.fromkeys([*(d["answer"] for d in docs), *notes])))
        return _response(above, kind, sources, pending_action=waiting[0].value)

    last = state["messages"][-1]
    text = _text(last) if isinstance(last, AIMessage) else ""
    text = re.sub(r"(?im)^\W*sources?\s*:.*$", "", text).replace("**", "").strip()
    unanswered = list(dict.fromkeys(d["answer"] for d in docs if not d["answered"]))
    if unanswered:
        if not sources and all(m.name == "search_clinic_docs" for m in tool_messages):
            text = unanswered[0]  # word for word, nothing added
        else:
            text = "\n\n".join([text, *(a for a in unanswered if a not in text)]).strip()
    return _response(text or rag.ERROR_MESSAGE, kind, sources)


def chat_turn(patient_id: str, thread_id: str, message: str | None = None, confirm: bool | None = None) -> dict:
    """A typed message, or the answer to the confirmation card (message is None)."""
    key = f"{patient_id}:{thread_id}"  # a patient can never reach another patient's chat
    config = {"configurable": {"thread_id": key, "patient_id": patient_id}, "recursion_limit": STEP_LIMIT}
    with _lock(key):
        snapshot = GRAPH.get_state(config)
        before = snapshot.values.get("messages", [])
        if message is None:
            if not any(task.interrupts for task in snapshot.tasks):
                return _response(NOTHING_PENDING, "error")
            turn = Command(resume=confirm)
        else:  # typing while a card is waiting counts as No
            turn = {"messages": [*_unanswered(before), HumanMessage(message)], "outcome": ""}
        seen = {m.id for m in before}
        try:
            state = GRAPH.invoke(turn, config)
        except GraphRecursionError:
            log.warning("chat: step limit reached")
            return _failure(STEP_LIMIT_MESSAGE, config, seen)
        except Exception as e:
            log.warning("chat: agent failed (%s)", type(e).__name__)
            return _failure(rag.ERROR_MESSAGE, config, seen)
        return _compose(state, [m for m in state["messages"] if m.id not in seen])
