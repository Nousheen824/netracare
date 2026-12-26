"""The ONLY place that reads the time. Naive clinic-local datetimes."""
from datetime import datetime

from . import config


def now() -> datetime:
    override = config.clinic_now_override()
    if override:
        return datetime.strptime(override, "%Y-%m-%d %H:%M")
    return datetime.now()  # the single allowed real-clock call
