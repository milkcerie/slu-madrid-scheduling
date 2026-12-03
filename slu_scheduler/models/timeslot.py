"""TimeSlot and MeetingPattern (Lucid class diagram: TimeSlot, MeetingPattern)."""
from datetime import time

DAYS = ["M", "T", "W", "Th"]
DAY_NAMES = {"M": "Mon", "T": "Tue", "W": "Wed", "Th": "Thu"}


def to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def from_minutes(m: int) -> time:
    return time(m // 60, m % 60)


def fmt(t: time) -> str:
    return t.strftime("%H:%M")


class TimeSlot:
    """One block of time on one day, e.g. Monday 09:30-10:50."""

    def __init__(self, day: str, start: time, end: time):
        if day not in DAYS:
            raise ValueError(f"Unknown day '{day}' (use M, T, W or Th)")
        if to_minutes(end) <= to_minutes(start):
            raise ValueError("A time slot must end after it starts")
        self.__day = day
        self.__start = start
        self.__end = end

    @property
    def day(self) -> str:
        return self.__day

    @property
    def start(self) -> time:
        return self.__start

    @property
    def end(self) -> time:
        return self.__end

    def overlaps(self, o: "TimeSlot") -> bool:
        """Two slots overlap if they are on the same day and their times intersect."""
        return (self.day == o.day
                and to_minutes(self.start) < to_minutes(o.end)
                and to_minutes(o.start) < to_minutes(self.end))

    def contains(self, o: "TimeSlot") -> bool:
        """True if o fits completely inside this slot (used for instructor availability)."""
        return (self.day == o.day
                and to_minutes(self.start) <= to_minutes(o.start)
                and to_minutes(o.end) <= to_minutes(self.end))

    def __eq__(self, o):
        return isinstance(o, TimeSlot) and (self.day, self.start, self.end) == (o.day, o.start, o.end)

    def __hash__(self):
        return hash((self.day, self.start, self.end))

    def __repr__(self):
        return f"{DAY_NAMES[self.day]} {fmt(self.start)}-{fmt(self.end)}"


class MeetingPattern:
    """The weekly slots one section meets in, e.g. 'MW-P1' = Mon + Wed 09:30-10:50."""

    def __init__(self, code: str, slots: list[TimeSlot]):
        if not slots:
            raise ValueError("A meeting pattern needs at least one time slot")
        self.__code = code
        self.__slots = list(slots)

    @property
    def code(self) -> str:
        return self.__code

    @property
    def slots(self) -> list[TimeSlot]:
        return list(self.__slots)

    def overlaps(self, o: "MeetingPattern") -> bool:
        return any(a.overlaps(b) for a in self.__slots for b in o.slots)

    def within_hours(self, open_: time, close: time) -> bool:
        """FR-13: every slot must start at/after opening and end at/before closing."""
        return all(to_minutes(open_) <= to_minutes(s.start) and to_minutes(s.end) <= to_minutes(close)
                   for s in self.__slots)

    def label(self) -> str:
        """Readable text, e.g. 'Mon/Wed 09:30-10:50'."""
        first = self.__slots[0]
        if all((s.start, s.end) == (first.start, first.end) for s in self.__slots):
            days = "/".join(DAY_NAMES[s.day] for s in self.__slots)
            return f"{days} {fmt(first.start)}-{fmt(first.end)}"
        return " + ".join(repr(s) for s in self.__slots)

    def __eq__(self, o):
        return isinstance(o, MeetingPattern) and set(self.__slots) == set(o.slots)

    def __hash__(self):
        return hash(frozenset(self.__slots))

    def __repr__(self):
        return f"MeetingPattern({self.code}: {self.label()})"
