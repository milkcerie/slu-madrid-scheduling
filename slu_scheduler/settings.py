"""Time slots and scheduling rules the Director can change (FR-06, FR-08)."""
from datetime import time

from .models.timeslot import DAYS, MeetingPattern, TimeSlot, fmt, to_minutes

OPEN = time(8, 0)       # FR-13 campus hours
CLOSE = time(20, 30)

SPLIT_POLICIES = ("alphabetical", "balanced", "conflict-aware")


class Period:
    """One standard class period, e.g. P1 = 09:30-10:50."""

    def __init__(self, pid: str, start: time, end: time):
        self.pid = pid
        self.start = start
        self.end = end

    def __repr__(self):
        return f"{self.pid} {fmt(self.start)}-{fmt(self.end)}"


DEFAULT_PERIODS = [Period(f"P{i + 1}", time(h, m), time(h2, m2)) for i, (h, m, h2, m2) in enumerate([
    (9, 30, 10, 50), (11, 0, 12, 20), (12, 30, 13, 50), (14, 0, 15, 20),
    (15, 30, 16, 50), (17, 0, 18, 20), (18, 30, 19, 50)])]


class Settings:
    def __init__(self):
        self.periods: list[Period] = list(DEFAULT_PERIODS)
        self.days: list[str] = list(DAYS)
        self.split_limit = 30                 # FR-07: more than this -> M1 / M2
        self.split_policy = "alphabetical"    # FR-08
        self.spanish_double = True            # 5-credit Spanish meets two periods in a row

    def set_periods(self, periods: list[Period]) -> None:
        """FR-06: any slot outside 08:00-20:30 is rejected."""
        for p in periods:
            if to_minutes(p.start) < to_minutes(OPEN) or to_minutes(p.end) > to_minutes(CLOSE):
                raise ValueError(f"{p.pid} ({fmt(p.start)}-{fmt(p.end)}) is outside campus hours 08:00-20:30")
            if to_minutes(p.end) <= to_minutes(p.start):
                raise ValueError(f"{p.pid} ends before it starts")
        self.periods = list(periods)

    def set_split(self, limit: int, policy: str) -> None:
        if limit < 2:
            raise ValueError("The split limit must be at least 2")
        if policy not in SPLIT_POLICIES:
            raise ValueError(f"Unknown split policy '{policy}'")
        self.split_limit, self.split_policy = limit, policy

    def period_of(self, t: time) -> Period | None:
        return next((p for p in self.periods if p.start == t), None)

    def pattern(self, days: list[str], first: int, length: int = 1) -> MeetingPattern:
        """Builds e.g. MW-P1 (days M+W, period 1) or TTh-P1P2 (two periods in a row)."""
        ps = self.periods[first:first + length]
        code = "".join(days) + "-" + "".join(p.pid for p in ps)
        return MeetingPattern(code, [TimeSlot(d, ps[0].start, ps[-1].end) for d in days])

    def to_dict(self) -> dict:
        return {"periods": [[p.pid, fmt(p.start), fmt(p.end)] for p in self.periods],
                "split_limit": self.split_limit, "split_policy": self.split_policy,
                "spanish_double": self.spanish_double}

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        if "periods" in d:
            s.set_periods([Period(pid, time.fromisoformat(a), time.fromisoformat(b)) for pid, a, b in d["periods"]])
        s.split_limit = d.get("split_limit", 30)
        s.split_policy = d.get("split_policy", "alphabetical")
        s.spanish_double = d.get("spanish_double", True)
        return s
