"""Engine + session. Every transaction starts with BEGIN IMMEDIATE so a
check-then-insert holds SQLite's write lock: two simultaneous bookings
serialise and the second one sees the first."""
from sqlalchemy import event
from sqlmodel import Session, create_engine

from . import config

_engine = None


def make_engine(url: str):
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _no_auto_begin(dbapi_conn, _rec):
        dbapi_conn.isolation_level = None  # we emit BEGIN ourselves

    @event.listens_for(engine, "begin")
    def _begin_immediate(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine(config.DB_URL)
    return _engine


def set_engine(url: str):
    global _engine
    _engine = make_engine(url)
    return _engine


def get_session():
    with Session(get_engine()) as s:
        yield s
