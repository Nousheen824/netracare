"""Settings. CLINIC_NOW is read at call time so tests can change it."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")  # variables already in the environment win

DATA_DIR = BACKEND_DIR / "data"
DB_URL = os.environ.get("NETRA_DB", "sqlite:///" + str(DATA_DIR.parent / "netracare.db"))

NEW_VISIT_MIN = 20
FOLLOW_UP_MIN = 10
MAX_DAYS_AHEAD = 30
PATIENT_CANCEL_HOURS = 2

DEFAULT_LLM_MODEL = "gemini-3.8-flash"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
LLM_TIMEOUT_SECONDS = 20


def clinic_now_override() -> str | None:
    return os.environ.get("CLINIC_NOW") or None

# Iteration 3: clinic documents + knowledge base (Chroma folder is gitignored)
DOCS_DIR = DATA_DIR / "pack3" / "documents"
CHROMA_DIR = Path(os.environ.get("CHROMA_DIR") or (DATA_DIR / "chroma"))
COLLECTION = "netracare_docs"
DEFAULT_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


def embedding_model() -> str:
    return (os.environ.get("EMBEDDING_MODEL") or "").strip() or DEFAULT_EMBEDDING_MODEL

