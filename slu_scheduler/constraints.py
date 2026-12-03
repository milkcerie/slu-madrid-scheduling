"""Scheduling rules (FR-10 to FR-13, FR-17 in srs).

Every rule is a subclass of the abstract Constraint class (NFR-08). The
SchedulingManager just loops over a list of Constraint objects and calls check()
on each one (polymorphism), so a new rule = a new subclass, nothing else changes.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .models import Classroom, MeetingPattern, Schedule, Section, Student
from .settings import CLOSE, OPEN


@dataclass
class Violation:
    rule: str
    message: str
    hard: bool
    students: list[Student] = field(default_factory=list)
    others: list[Section] = field(default_factory=list)


class Constraint(ABC):
    name = "constraint"
    hard = True

    @abstractmethod
    def check(self, section: Section, pattern: MeetingPattern, room: Classroom | None,
              schedule: Schedule) -> list[Violation]:
        """Returns the problems placing `section` at pattern/room would cause (empty list = OK)."""

    def _v(self, message, students=None, others=None) -> Violation:
        return Violation(self.name, message, self.hard, students or [], others or [])


def _others(section: Section, schedule: Schedule) -> list[Section]:
    return [s for s in schedule.placed() if s is not section]


class InstructorAvailableConstraint(Constraint):
    name = "Instructor available"

    def check(self, section, pattern, room, schedule):
        who = section.instructor
        if who is None:
            return [self._v(f"{section.section_id()} has no instructor.")]
        if section.course.fixed_pattern is not None and pattern != section.course.fixed_pattern:
            return [self._v(f"{section.section_id()} must meet at {section.course.fixed_pattern.label()}.")]
        if not who.is_available(pattern, section.course.code):
            return [self._v(f"{who.name} is not available {pattern.label()}.")]
        return []


class InstructorNoOverlapConstraint(Constraint):
    name = "Instructor has no other class"

    def check(self, section, pattern, room, schedule):
        if section.instructor is None:
            return []
        clash = [o for o in _others(section, schedule)
                 if o.instructor is section.instructor and o.pattern.overlaps(pattern)]
        if clash:
            ids = ", ".join(o.section_id() for o in clash)
            return [self._v(f"{section.instructor.name} already teaches {ids} at that time.", others=clash)]
        return []


class RoomAssignedConstraint(Constraint):
    name = "Has a classroom"

    def check(self, section, pattern, room, schedule):
        return [] if room is not None else [self._v(f"{section.section_id()} has no classroom.")]


class RoomCapacityConstraint(Constraint):
    name = "Room seats the group"

    def check(self, section, pattern, room, schedule):
        if room is not None and not room.fits(section.size()):
            return [self._v(f"{room.room_id} seats {room.capacity}, but {section.section_id()} "
                            f"has {section.size()} students.")]
        return []


class RoomFreeConstraint(Constraint):
    name = "Room is free"

    def check(self, section, pattern, room, schedule):
        if room is None:
            return []
        out = []
        if not room.is_available(pattern):
            out.append(self._v(f"{room.room_id} is blocked at {pattern.label()}."))
        clash = [o for o in _others(section, schedule) if o.room is room and o.pattern.overlaps(pattern)]
        if clash:
            out.append(self._v(f"{room.room_id} is already used by "
                               f"{', '.join(o.section_id() for o in clash)} at that time.", others=clash))
        return out


class OperatingHoursConstraint(Constraint):
    name = "Inside campus hours"

    def check(self, section, pattern, room, schedule):
        if not pattern.within_hours(OPEN, CLOSE):
            return [self._v(f"{pattern.label()} is outside campus hours (08:00-20:30).")]
        return []


class StudentConflictConstraint(Constraint):
    """FR-11. Soft: the engine avoids it, but if impossible it minimises and reports it."""
    name = "Students are free"
    hard = False

    def check(self, section, pattern, room, schedule):
        out = []
        mine = {st.name for st in section.students}
        for o in _others(section, schedule):
            if o.course is section.course or not o.pattern.overlaps(pattern):
                continue
            shared = [st for st in o.students if st.name in mine]
            if shared:
                names = ", ".join(st.name for st in shared[:3]) + ("..." if len(shared) > 3 else "")
                out.append(self._v(f"{len(shared)} student(s) ({names}) also take {o.section_id()} at that time.",
                                   students=shared, others=[o]))
        return out


def default_constraints() -> list[Constraint]:
    return [InstructorAvailableConstraint(), InstructorNoOverlapConstraint(), RoomAssignedConstraint(),
            RoomCapacityConstraint(), RoomFreeConstraint(), OperatingHoursConstraint(),
            StudentConflictConstraint()]
