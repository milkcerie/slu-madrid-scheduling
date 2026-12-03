"""Course and Section (Lucid class diagram). Student lives in person.py (it is a Person).

A Course is what students register for. A Section is one schedulable group of it:
the whole course (label ''), or M1 / M2 when the course has more than 30 students (FR-07).
A Section also holds its placement (meeting pattern + classroom + locked flag),
so there is no separate Assignment class.
"""
from .classroom import Classroom
from .person import Faculty, Student
from .timeslot import MeetingPattern, TimeSlot


class Course:
    def __init__(self, code: str, name: str, credits: int | None = None, instructor: Faculty | None = None):
        self.code = code
        self.name = name
        self.credits = credits
        self.instructor = instructor
        self.students: list[Student] = []
        self.needs_double = False                           # meets two periods in a row
        self.fixed_pattern: MeetingPattern | None = None    # e.g. Art at the Prado: Tue class + Thu museum
        self.preferred: list[TimeSlot] = []                  # soft preference ("prefers second period")

    def enrollment(self) -> int:
        return len(self.students)

    def needs_split(self, limit: int = 30) -> bool:
        return self.enrollment() > limit

    def is_spanish_5_credit(self) -> bool:
        return self.credits == 5

    def __repr__(self):
        return f"Course({self.code})"


class Section:
    def __init__(self, course: Course, label: str = "", students: list[Student] | None = None):
        self.course = course
        self.label = label                       # '', 'M1' or 'M2'
        self.students: list[Student] = list(students if students is not None else course.students)
        self.pattern: MeetingPattern | None = None
        self.room: Classroom | None = None
        self.locked = False

    @property
    def instructor(self) -> Faculty | None:
        return self.course.instructor

    def size(self) -> int:
        return len(self.students)

    def section_id(self) -> str:
        return f"{self.course.code} {self.label}".strip()

    def is_placed(self) -> bool:
        return self.pattern is not None

    def overlaps(self, o: "Section") -> bool:
        return self.is_placed() and o.is_placed() and self.pattern.overlaps(o.pattern)

    def __repr__(self):
        where = f"{self.pattern.label()} {self.room.room_id if self.room else ''}" if self.pattern else "unscheduled"
        return f"Section({self.section_id()}: {where})"
