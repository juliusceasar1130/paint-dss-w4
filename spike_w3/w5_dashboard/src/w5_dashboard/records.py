"""Normalized records shared by the file adapters and the dashboard queries."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
DAY_STARTS = {"11h": time(5), "10h": time(6), "8h": time(8)}
MID_ENDS = {"11h": time(4), "10h": time(3), "8h": time(1)}
ANCHOR_TOL = timedelta(minutes=3)
PLAN_ANCHOR = {"plan_anchor", "plan_anchor_gated"}


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp requires an offset")
    return parsed.astimezone(SHANGHAI)


def number(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError("expected a finite JSON number")
    return value


@dataclass(frozen=True)
class ShiftKey:
    day: date
    kind: str

    def anchor(self, shift_type: str, hour: int) -> datetime:
        start = DAY_STARTS[shift_type] if self.kind == "day" else time(16, 30)
        return datetime.combine(self.day, start, SHANGHAI) + timedelta(hours=hour)

    def end(self, shift_type: str) -> datetime:
        if self.kind == "day":
            return datetime.combine(self.day, time(16, 30), SHANGHAI)
        return datetime.combine(self.day + timedelta(days=1), MID_ENDS[shift_type], SHANGHAI)


@dataclass(frozen=True)
class ShiftReading:
    key: ShiftKey
    shift_type: str
    actual: int | None
    target: float | None
    prediction: float | None
    shadow: float | None
    source: str | None
    gated: bool
    grade: str | None


@dataclass(frozen=True)
class Frame:
    at: datetime
    source_at: datetime | None
    guard: str
    lag_minutes: float | None
    shift: ShiftReading | None
    total_actual: int | None
    total_target: float | None
    total_prediction: float | None
    alerts: tuple[dict, ...]
    next_shift: dict | None

    @property
    def production_date(self) -> date:
        return self.shift.key.day if self.shift else self.at.date()


@dataclass(frozen=True)
class Settlement:
    key: ShiftKey
    actual: int | None
    anchor_at: datetime | None
    prediction: float | None
    error: float | None
    passed: bool | None
    reason: str
    tolerance: float
    published_at: datetime
    actual_published_at: datetime | None = None
