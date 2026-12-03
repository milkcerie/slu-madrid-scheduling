"""SchedulingManager: builds sections, generates the timetable and checks changes (FR-07 to FR-18).

How generate() works, in short:
  1. Make the sections: one per course, or M1 + M2 when the course has more than 30 students.
  2. Keep every section that was locked in the previous schedule exactly where it was (FR-18).
  3. Place the remaining sections one by one, most constrained first (fewest possible time
     patterns, then biggest group). For each section, try every meeting pattern and the smallest
     free room that fits, skip anything that breaks a hard constraint, and pick the option with
     the lowest cost (cost = mostly student clashes).
  4. Repair: sections that still have student clashes are moved if a better option exists.
  5. Sections that could not be placed get a reason explaining what blocked them (FR-14).
"""
import re
from collections import Counter
from dataclasses import dataclass

from .constraints import Constraint, Violation, default_constraints
from .dataset import Dataset
from .models import Classroom, Course, MeetingPattern, Person, Schedule, Section
from .settings import Settings


@dataclass
class Option:
    pattern: MeetingPattern
    room: Classroom | None
    violations: list[Violation]
    cost: float

    @property
    def hard_ok(self) -> bool:
        return not any(v.hard for v in self.violations)

    def clashed_students(self) -> int:
        return sum(len(v.students) for v in self.violations if not v.hard)


@dataclass
class ReportRow:
    kind: str            # Conflict / Student clash / Unscheduled
    sections: list[str]
    message: str


def natural_key(name: str):
    """'Student 2' sorts before 'Student 10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


class SchedulingManager:
    def __init__(self, data: Dataset, settings: Settings, constraints: list[Constraint] | None = None):
        self.data = data
        self.settings = settings
        self.constraints = constraints or default_constraints()

    # ------------------------------------------------------------------ sections (FR-07, FR-08)
    def build_sections(self) -> list[Section]:
        sections = []
        for course in sorted(self.data.schedulable_courses(), key=lambda c: c.code):
            if not course.needs_split(self.settings.split_limit):
                sections.append(Section(course))
                continue
            m1, m2 = self.split_students(course)
            sections += [Section(course, "M1", m1), Section(course, "M2", m2)]
        return sections

    def split_students(self, course: Course):
        students = list(course.students)
        if self.settings.split_policy == "balanced":
            return students[0::2], students[1::2]         # alternate, in registration order
        students.sort(key=lambda s: natural_key(s.name))  # alphabetical (also the start for conflict-aware)
        half = (len(students) + 1) // 2
        return students[:half], students[half:]

    # ------------------------------------------------------------------ possible times
    def periods_needed(self, course: Course) -> int:
        if course.needs_double or (self.settings.spanish_double and course.is_spanish_5_credit()):
            return 2
        return 1

    def candidate_patterns(self, course: Course) -> list[MeetingPattern]:
        """Every weekly pattern the course could use, before checking any constraint."""
        if course.fixed_pattern is not None:
            return [course.fixed_pattern]
        length = self.periods_needed(course)
        days = self.settings.days
        if course.needs_double:                        # 'two classes in a row' = one double meeting a week
            day_sets = [[d] for d in days]
        else:                                          # same period Mon/Wed or Tue/Thu
            day_sets = [ds for ds in (["M", "W"], ["T", "Th"]) if all(d in days for d in ds)]
        out = []
        for ds in day_sets:
            for first in range(len(self.settings.periods) - length + 1):
                out.append(self.settings.pattern(ds, first, length))
        return out

    def available_patterns(self, section: Section) -> list[MeetingPattern]:
        who = section.instructor
        if who is None:
            return []
        return [p for p in self.candidate_patterns(section.course) if who.is_available(p, section.course.code)]

    # ------------------------------------------------------------------ checking (FR-10..13, FR-17)
    def check(self, section: Section, pattern: MeetingPattern, room: Classroom | None,
              schedule: Schedule) -> list[Violation]:
        """Runs every constraint (polymorphism: each one checks its own rule)."""
        out = []
        for c in self.constraints:
            out += c.check(section, pattern, room, schedule)
        return out

    def _cost(self, section, pattern, violations, schedule) -> float:
        cost = 10 * sum(len(v.students) for v in violations if not v.hard)
        if any(p.overlaps(s) for p in section.course.preferred for s in pattern.slots):
            cost -= 3
        busy = Counter(s for o in schedule.placed() if o is not section for s in o.pattern.slots)
        cost += 0.3 * sum(busy[s] for s in pattern.slots)          # spread classes over the week
        last = self.settings.periods[-1]
        if any(s.end == last.end for s in pattern.slots):
            cost += 1                                               # avoid the 18:30 period if possible
        return cost

    def options(self, section: Section, schedule: Schedule, include_invalid: bool = False) -> list[Option]:
        """All ways to place a section, best first. Used by generate() and by the edit dialog."""
        out = []
        rooms = sorted(self.data.rooms, key=lambda r: r.capacity)   # FR-12: smallest suitable room first
        patterns = self.candidate_patterns(section.course) if include_invalid else self.available_patterns(section)
        for p in patterns:
            best = None
            for room in rooms or [None]:
                v = self.check(section, p, room, schedule)
                opt = Option(p, room, v, 0)
                if opt.hard_ok:
                    best = opt
                    break
                if best is None and room is not None and room.fits(section.size()):
                    best = opt
            if best is None:
                best = Option(p, None, self.check(section, p, None, schedule), 0)
            if best.hard_ok or include_invalid:
                best.cost = self._cost(section, p, best.violations, schedule) + (0 if best.hard_ok else 1000)
                out.append(best)
        return sorted(out, key=lambda o: o.cost)

    # ------------------------------------------------------------------ generate (FR-09, FR-18)
    def generate(self, name: str = "Draft", created_by: Person | None = None,
                 previous: Schedule | None = None) -> Schedule:
        schedule = Schedule(name, created_by)
        for s in self.build_sections():
            schedule.add(s)
        if previous is not None:
            for old in previous.sections:
                new = schedule.find(old.section_id())
                if old.locked and old.is_placed() and new is not None:
                    new.students = [st for st in new.course.students if st.name in {x.name for x in old.students}] \
                        if old.label else new.students
                    schedule.move(new, old.pattern, self.data.room(old.room.room_id) if old.room else None)
                    new.locked = True

        todo = [s for s in schedule.sections if not s.locked]
        todo.sort(key=lambda s: (len(self.available_patterns(s)) or 999, -s.size()))
        for s in todo:
            opts = self.options(s, schedule)
            if opts:
                schedule.move(s, opts[0].pattern, opts[0].room)
            else:
                schedule.reasons[s.section_id()] = self.explain(s, schedule)

        self._repair(schedule, todo)
        if self.settings.split_policy == "conflict-aware":
            self.rebalance_groups(schedule)
        return schedule

    def _repair(self, schedule: Schedule, movable: list[Section], passes: int = 3) -> None:
        for _ in range(passes):
            moved = False
            for s in movable:
                if not s.is_placed():
                    continue
                now = Option(s.pattern, s.room, self.check(s, s.pattern, s.room, schedule), 0)
                if now.clashed_students() == 0:
                    continue
                keep = (s.pattern, s.room)
                schedule.move(s, None, None)
                opts = self.options(s, schedule)
                if opts and opts[0].clashed_students() < now.clashed_students():
                    schedule.move(s, opts[0].pattern, opts[0].room)
                    moved = True
                else:
                    schedule.move(s, *keep)
            if not moved:
                break

    def rebalance_groups(self, schedule: Schedule) -> None:
        """Conflict-aware split: put each student in the M1/M2 group that clashes least with their other classes."""
        by_course: dict[str, list[Section]] = {}
        for s in schedule.sections:
            if s.label:
                by_course.setdefault(s.course.code, []).append(s)
        for groups in by_course.values():
            if not all(g.is_placed() for g in groups):
                continue
            everyone = sorted({st for g in groups for st in g.students}, key=lambda st: natural_key(st.name))
            cap = -(-len(everyone) // len(groups))
            for g in groups:
                g.students = []

            def clashes(student, group):
                return sum(1 for o in schedule.by_student(student)
                           if o.course is not group.course and o.overlaps(group))
            for st in everyone:
                open_groups = [g for g in groups if g.size() < cap]
                min(open_groups, key=lambda g: clashes(st, g)).students.append(st)

    # ------------------------------------------------------------------ reports (FR-11, FR-14, FR-16)
    def explain(self, section: Section, schedule: Schedule) -> str:
        sid = section.section_id()
        who = section.instructor
        if who is None:
            return f"{sid}: no instructor is assigned, so it cannot be scheduled."
        if self.data.rooms and not any(r.fits(section.size()) for r in self.data.rooms):
            return f"{sid}: {section.size()} students, but no classroom is big enough."
        possible = self.available_patterns(section)
        if not possible:
            return f"{sid}: none of the standard time patterns fit {who.name}'s availability."
        # For each possible time, keep the most important reason it failed (instructor before room).
        reasons = []
        for opt in self.options(section, schedule, include_invalid=True):
            if opt.pattern not in possible:
                continue
            hard = [v for v in opt.violations if v.hard]
            main = next((v for v in hard if v.rule.startswith("Instructor")), hard[0] if hard else None)
            if main:
                reasons.append(f"{opt.pattern.label()}: {main.message}")
        detail = " ".join(reasons[:4])
        return f"{sid}: no free option in {who.name}'s availability. {detail}"

    def conflicts(self, schedule: Schedule) -> list[ReportRow]:
        rows, seen = [], set()
        for s in schedule.placed():
            for v in self.check(s, s.pattern, s.room, schedule):
                ids = sorted([s.section_id()] + [o.section_id() for o in v.others])
                key = (v.rule, tuple(ids))
                if key in seen:
                    continue
                seen.add(key)
                kind = "Conflict" if v.hard else "Student clash"
                rows.append(ReportRow(kind, ids, f"{s.section_id()}: {v.message}"))
        for s in schedule.unscheduled:
            rows.append(ReportRow("Unscheduled", [s.section_id()],
                                  schedule.reasons.get(s.section_id()) or self.explain(s, schedule)))
        order = {"Conflict": 0, "Student clash": 1, "Unscheduled": 2}
        return sorted(rows, key=lambda r: order[r.kind])

    def stats(self, schedule: Schedule) -> dict:
        rows = self.conflicts(schedule)
        return {"sections": len(schedule.sections), "scheduled": len(schedule.placed()),
                "unscheduled": len(schedule.unscheduled),
                "conflicts": sum(r.kind == "Conflict" for r in rows),
                "student_clashes": sum(r.kind == "Student clash" for r in rows)}
