"""Person (abstract), Director, Faculty and Student (Lucid class diagram).

These are the three user types. All of them can log in (FR-21/22), with different rights:
  Director - full access (import, generate, edit, save, manage users)
  Faculty  - an instructor; read-only, sees every timetable, starts on their own
  Student  - read-only, sees and exports only their own timetable
Faculty and Student objects are also created by the importer (one per instructor /
per student row). Such a person has no account until the Director registers one
with the same name, so has_account() is False for them.
"""
from abc import ABC, abstractmethod
from datetime import datetime
from enum import Enum

from .timeslot import MeetingPattern, TimeSlot


class Role(Enum):
    DIRECTOR = "DIRECTOR"
    FACULTY = "FACULTY"
    STUDENT = "STUDENT"


class Person(ABC):
    def __init__(self, name: str, email: str = "", role: Role = Role.FACULTY):
        self._name = name.strip()
        self._email = email.strip().lower()
        self._role = role
        self.password_hash: bytes | None = None   # set by AuthService, never plain text (NFR-11)
        self.salt: bytes | None = None
        self.failed_attempts = 0
        self.locked_until: datetime | None = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def email(self) -> str:
        return self._email

    @property
    def role(self) -> Role:
        return self._role

    def display_name(self) -> str:
        return f"{self._name} ({self._role.value.title()})"

    @abstractmethod
    def can_edit(self) -> bool:
        """Polymorphism: each subclass decides what it may change."""

    def can_view_all(self) -> bool:
        """Polymorphism: may this user look at other people's timetables? (Student overrides.)"""
        return True

    def visible_sections(self, schedule) -> list:
        """The sections this user is allowed to see."""
        return list(schedule.sections)

    def start_filter(self) -> tuple[str, str]:
        """Which timetable the GUI shows first after login: (filter kind, value)."""
        return "All classes", ""

    def is_locked(self, now: datetime | None = None) -> bool:
        now = now or datetime.now()
        return self.locked_until is not None and now < self.locked_until

    def has_account(self) -> bool:
        return self.password_hash is not None


class Director(Person):
    """Full access: import, generate, edit, save, manage users."""

    def __init__(self, name: str, email: str = ""):
        super().__init__(name, email, Role.DIRECTOR)

    def can_edit(self) -> bool:
        return True

    def can_manage_users(self) -> bool:
        return True


class Faculty(Person):
    """Instructor. Read-only in the app: can view, filter and export timetables."""

    def __init__(self, name: str, email: str = ""):
        super().__init__(name, email, Role.FACULTY)
        self.instructor_id = name.strip()
        # The availability sheet has one row per course, so availability is stored per course code.
        # No entry (or an empty list) for a course = no availability given = any time.
        self.availability: dict[str, list[TimeSlot]] = {}
        self.courses: list = []                   # list[Course]

    def can_edit(self) -> bool:
        return False

    def start_filter(self) -> tuple[str, str]:
        return "Instructor", self.name

    def add_availability(self, course_code: str, slot: TimeSlot) -> None:
        """Adds a window and merges it with touching windows on the same day
        (so 'first or second period' becomes one 09:30-12:20 window)."""
        from .timeslot import DAYS, to_minutes, from_minutes
        current = self.availability.get(course_code, [])
        slots = sorted(current + [slot], key=lambda s: (DAYS.index(s.day), to_minutes(s.start)))
        merged: list[TimeSlot] = []
        for s in slots:
            last = merged[-1] if merged else None
            if last and last.day == s.day and to_minutes(s.start) <= to_minutes(last.end) + 10:
                end = max(to_minutes(last.end), to_minutes(s.end))
                merged[-1] = TimeSlot(s.day, last.start, from_minutes(end))
            else:
                merged.append(s)
        self.availability[course_code] = merged

    def is_available(self, p: MeetingPattern, course_code: str) -> bool:
        windows = self.availability.get(course_code)
        if not windows:
            return True
        return all(any(w.contains(s) for w in windows) for s in p.slots)

    def teaching_load(self) -> int:
        return len(self.courses)

    def sections(self, s) -> list:
        """All sections this instructor teaches in schedule s."""
        return s.by_instructor(self.name)


class Student(Person):
    """A student from the enrollment sheet. With an account: read-only, own timetable only."""

    def __init__(self, name: str, email: str = ""):
        super().__init__(name, email, Role.STUDENT)
        self.student_id = self.name
        self.courses: list = []                   # list[Course]

    def can_edit(self) -> bool:
        return False

    def can_view_all(self) -> bool:
        return False

    def visible_sections(self, schedule) -> list:
        return schedule.by_student(self.name)

    def start_filter(self) -> tuple[str, str]:
        return "Student", self.name

    def sections(self, s) -> list:
        return s.by_student(self.name)

    def __repr__(self):
        return f"Student({self.name})"
