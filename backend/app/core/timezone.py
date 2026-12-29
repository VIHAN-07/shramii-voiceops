"""IST timezone helpers — tomorrow is always computed dynamically."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def get_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def now_ist() -> datetime:
    return datetime.now(get_tz())


def today_ist() -> date:
    return now_ist().date()


def tomorrow_ist() -> date:
    return today_ist() + timedelta(days=1)


def parse_slot_bounds(service_date: date, slot_label: str) -> tuple[datetime, datetime]:
    """Parse '09:00-11:00' into timezone-aware IST start/end datetimes."""
    start_str, end_str = slot_label.split("-")
    sh, sm = (int(p) for p in start_str.split(":"))
    eh, em = (int(p) for p in end_str.split(":"))
    tz = get_tz()
    return (
        datetime.combine(service_date, time(sh, sm), tzinfo=tz),
        datetime.combine(service_date, time(eh, em), tzinfo=tz),
    )


def utc_now_iso() -> str:
    return now_ist().isoformat()
