"""Classroom (Lucid class diagram)."""
from .timeslot import MeetingPattern, TimeSlot


class Classroom:
    def __init__(self, room_id: str, capacity: int, unavailable: list[TimeSlot] | None = None):
        if capacity <= 0:
            raise ValueError(f"{room_id}: capacity must be a positive number")
        self.room_id = room_id.strip()
        self.capacity = int(capacity)
        self.unavailable: list[TimeSlot] = list(unavailable or [])

    def fits(self, n: int) -> bool:
        return n <= self.capacity

    def is_available(self, p: MeetingPattern) -> bool:
        """False if the room is blocked (e.g. reserved) at any time of pattern p."""
        return not any(b.overlaps(s) for b in self.unavailable for s in p.slots)

    def __repr__(self):
        return f"Classroom({self.room_id}, {self.capacity})"
