"""Simple login + role dependencies.

NOT REAL SECURITY: no passwords, tokens live in memory and vanish on restart.
It exists so the server can tell patient/doctor/staff apart and enforce
ownership. A real deployment needs real authentication."""
import re
import secrets

from fastapi import Depends, Header
from sqlmodel import Session, select

from .db import get_session
from .models import Doctor, Patient
from .rules import Refusal

_TOKENS: dict[str, dict] = {}


class RefusalError(Exception):
    """Carries a Refusal (or an auth failure) to the JSON error handler."""
    def __init__(self, r: Refusal):
        self.r = r
        self.emergency: str | None = None  # set when the reason was a red flag


def fail(code: str, message: str, status: int) -> RefusalError:
    return RefusalError(Refusal(code, message, status))


def _norm(s: str) -> str:
    return " ".join(s.split()).lower()


def next_patient_id(db: Session) -> str:
    nums = [int(p[1:]) for p in db.exec(select(Patient.patient_id)).all() if p[1:].isdigit()]
    return f"P{max(nums + [25]) + 1}"


def find_or_create_patient(db: Session, mobile: str, name: str) -> Patient:
    """Existing mobile: name must match (else 401). New mobile: create."""
    if not re.fullmatch(r"\d{10}", mobile):
        raise fail("INVALID_MOBILE", "Mobile number must be exactly 10 digits.", 422)
    p = db.exec(select(Patient).where(Patient.mobile == mobile)).first()
    if p:
        if _norm(p.name) != _norm(name):
            raise fail("LOGIN_FAILED", "That mobile number is registered under a different name.", 401)
        return p
    p = Patient(patient_id=next_patient_id(db), name=" ".join(name.split()), mobile=mobile)
    db.add(p)
    db.flush()
    return p


def login(db: Session, body) -> tuple[str, dict]:
    if body.role == "patient":
        if not body.mobile or not body.name:
            raise fail("LOGIN_FAILED", "Mobile and name are required.", 401)
        p = find_or_create_patient(db, body.mobile, body.name)
        db.commit()
        user = {"role": "patient", "patient_id": p.patient_id, "name": p.name}
    elif body.role == "doctor":
        d = db.get(Doctor, body.doctor_id or "")
        if not d:
            raise fail("LOGIN_FAILED", "Unknown doctor.", 401)
        user = {"role": "doctor", "doctor_id": d.doctor_id, "name": d.name}
    else:
        if not body.name or not body.name.strip():
            raise fail("LOGIN_FAILED", "Staff name is required.", 401)
        user = {"role": "staff", "name": body.name.strip()}
    token = secrets.token_urlsafe(24)
    _TOKENS[token] = user
    return token, user


def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = (authorization or "").removeprefix("Bearer ").strip()
    user = _TOKENS.get(token)
    if not user:
        raise fail("UNAUTHENTICATED", "Please log in.", 401)
    return user


def require_roles(*roles: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise fail("FORBIDDEN", "Your role is not allowed to do this.", 403)
        return user
    return dep
