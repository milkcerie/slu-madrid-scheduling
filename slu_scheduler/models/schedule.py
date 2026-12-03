"""Schedule (Lucid class diagram): the collection of Sections and where they are placed."""
from datetime import datetime

from .classroom import Classroom
from .course import Section, Student
from .person import Person
from .timeslot import MeetingPattern


class Schedule:
    def __init__(self, name: str = "Draft", created_by: Person | None = None, schedule_id: int | None = None):
        self.schedule_id = schedule_id          # set by the Database when saved
        self.name = name
        self.created_by = created_by
        self.created_at = datetime.now()
        self.sections: list[Section] = []
        self.reasons: dict[str, str] = {}        # section_id -> why it could not be placed (FR-14)

    # ---- changing the schedule
    def add(self, section: Section) -> None:
        self.sections.append(section)

    def remove(self, section: Section) -> None:
        self.sections.remove(section)

    def move(self, section: Section, pattern: MeetingPattern | None, room: Classroom | None) -> None:
        section.pattern = pattern
        section.room = room
        if pattern is not None:
            self.reasons.pop(section.section_id(), None)

    # ---- reading the schedule
    @property
    def unscheduled(self) -> list[Section]:
        return [s for s in self.sections if not s.is_placed()]

    def placed(self) -> list[Section]:
        return [s for s in self.sections if s.is_placed()]

    def find(self, section_id: str) -> Section | None:
        return next((s for s in self.sections if s.section_id() == section_id), None)

    def by_instructor(self, name: str) -> list[Section]:
        return [s for s in self.sections if s.instructor and s.instructor.name == name]

    def by_room(self, room_id: str) -> list[Section]:
        return [s for s in self.sections if s.room and s.room.room_id == room_id]

    def by_student(self, student: Student | str) -> list[Section]:
        name = student if isinstance(student, str) else student.name
        return [s for s in self.sections if any(st.name == name for st in s.students)]

    def by_course(self, code: str) -> list[Section]:
        return [s for s in self.sections if s.course.code == code]
