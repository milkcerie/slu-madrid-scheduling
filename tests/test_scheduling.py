from slu_scheduler.constraints import (InstructorAvailableConstraint, InstructorNoOverlapConstraint,
                                      OperatingHoursConstraint, RoomAssignedConstraint, RoomCapacityConstraint,
                                      RoomFreeConstraint, StudentConflictConstraint)
from slu_scheduler.models import MeetingPattern, Schedule, Section
from slu_scheduler.scheduling_manager import SchedulingManager, natural_key
from slu_scheduler.settings import Settings

from conftest import slot

S = Settings()
MW1, TT1 = S.pattern(["M", "W"], 0), S.pattern(["T", "Th"], 0)


def placed(tiny, code, pattern, room):
    sch = Schedule()
    sec = Section(tiny.courses[code])
    sch.add(sec)
    sch.move(sec, pattern, room)
    return sch


# ---------------------------------------------------------------- each constraint
def test_instructor_available(tiny):
    c = InstructorAvailableConstraint()
    sec = Section(tiny.courses["MADR 1000"])
    assert c.check(sec, MW1, None, Schedule()) == []
    tiny.faculty["Ana Ruiz"].add_availability("MADR 1000", slot("T", (9, 30), (10, 50)))
    tiny.faculty["Ana Ruiz"].add_availability("MADR 1000", slot("Th", (9, 30), (10, 50)))
    assert c.check(sec, MW1, None, Schedule())[0].hard
    assert c.check(sec, TT1, None, Schedule()) == []
    tiny.courses["MADR 1000"].instructor = None
    assert "no instructor" in c.check(sec, TT1, None, Schedule())[0].message


def test_fixed_pattern_must_be_used(tiny):
    course = tiny.courses["MADR 1000"]
    course.fixed_pattern = MeetingPattern("fixed", [slot("T", (14, 0), (15, 20)), slot("Th", (16, 0), (17, 20))])
    v = InstructorAvailableConstraint().check(Section(course), MW1, None, Schedule())
    assert v and "must meet" in v[0].message


def test_instructor_no_overlap(tiny):
    sch = placed(tiny, "MADR 1000", MW1, tiny.rooms[1])
    other = Section(tiny.courses["MADR 2000"])                 # same instructor (Ana)
    assert InstructorNoOverlapConstraint().check(other, MW1, None, sch)
    assert InstructorNoOverlapConstraint().check(other, TT1, None, sch) == []


def test_room_assigned_capacity_and_free(tiny):
    small, big = tiny.rooms
    sec = Section(tiny.courses["MADR 1000"])                   # 3 students
    assert RoomAssignedConstraint().check(sec, MW1, None, Schedule())
    assert RoomCapacityConstraint().check(sec, MW1, small, Schedule())
    assert RoomCapacityConstraint().check(sec, MW1, big, Schedule()) == []
    sch = placed(tiny, "MADR 3000", MW1, big)
    assert RoomFreeConstraint().check(sec, MW1, big, sch)
    assert RoomFreeConstraint().check(sec, TT1, big, sch) == []
    assert RoomFreeConstraint().check(sec, TT1, None, sch) == []
    small.unavailable.append(slot("M", (9, 0), (10, 0)))
    assert "blocked" in RoomFreeConstraint().check(sec, MW1, small, Schedule())[0].message


def test_operating_hours():
    late = MeetingPattern("late", [slot("M", (19, 30), (21, 0))])
    assert OperatingHoursConstraint().check(None, late, None, Schedule())
    assert OperatingHoursConstraint().check(None, MW1, None, Schedule()) == []


def test_student_conflict_is_soft(tiny):
    sch = placed(tiny, "MADR 3000", MW1, tiny.rooms[1])        # Students 1, 2
    v = StudentConflictConstraint().check(Section(tiny.courses["MADR 1000"]), MW1, None, sch)
    assert len(v) == 1 and not v[0].hard and len(v[0].students) == 2


# ---------------------------------------------------------------- manager
def test_natural_sort():
    assert sorted(["Student 10", "Student 2"], key=natural_key) == ["Student 2", "Student 10"]


def test_split_policies(tiny):
    s = Settings()
    s.set_split(2, "alphabetical")
    m = SchedulingManager(tiny, s)
    secs = m.build_sections()
    assert [x.section_id() for x in secs if x.course.code == "MADR 1000"] == ["MADR 1000 M1", "MADR 1000 M2"]
    m1, m2 = [x for x in secs if x.course.code == "MADR 1000"]
    assert [st.name for st in m1.students] == ["Student 1", "Student 2"]
    s.set_split(2, "balanced")
    b1, b2 = SchedulingManager(tiny, s).split_students(tiny.courses["MADR 1000"])
    assert [st.name for st in b1] == ["Student 1", "Student 3"]


def test_generate_tiny_has_no_conflicts(tiny):
    m = SchedulingManager(tiny, Settings())
    sch = m.generate("t")
    st = m.stats(sch)
    assert st == {"sections": 3, "scheduled": 3, "unscheduled": 0, "conflicts": 0, "student_clashes": 0}
    for s in sch.sections:
        assert s.room.fits(s.size())


def test_unschedulable_gets_reason(tiny):
    tiny.courses["MADR 3000"].instructor = None
    m = SchedulingManager(tiny, Settings())
    sch = m.generate()
    rows = [r for r in m.conflicts(sch) if r.kind == "Unscheduled"]
    assert rows and "no instructor" in rows[0].message


def test_no_room_big_enough(tiny):
    tiny.rooms = tiny.rooms[:1]                               # only the 2-seat room
    m = SchedulingManager(tiny, Settings())
    sch = m.generate()
    assert "no classroom is big enough" in m.explain(sch.find("MADR 1000"), sch)


def test_locked_section_survives_regenerate(tiny):
    m = SchedulingManager(tiny, Settings())
    first = m.generate()
    sec = first.find("MADR 1000")
    target = S.pattern(["T", "Th"], 6)
    first.move(sec, target, tiny.rooms[1])
    sec.locked = True
    again = m.generate(previous=first)
    assert again.find("MADR 1000").pattern == target and again.find("MADR 1000").locked


def test_sample_data_end_to_end(sample_data):
    m = SchedulingManager(sample_data, Settings())
    sch = m.generate()
    st = m.stats(sch)
    assert st["conflicts"] == 0                                # no hard rule broken
    assert st["scheduled"] >= 29
    assert sch.find("UC3M 13205") is not None and not sch.find("UC3M 13205").is_placed()
    museum = sch.find("MADR 3021")
    assert museum.pattern == sample_data.courses["MADR 3021"].fixed_pattern
    for s in sch.placed():                                     # every hard rule holds
        assert all(not v.hard for v in m.check(s, s.pattern, s.room, sch))


def test_conflict_aware_split(sample_data):
    s = Settings()
    s.set_split(20, "conflict-aware")
    m = SchedulingManager(sample_data, s)
    sch = m.generate()
    groups = [x for x in sch.sections if x.label]
    assert groups                                             # some courses were split
    for code in {g.course.code for g in groups}:
        gs = [g for g in groups if g.course.code == code]
        assert sum(g.size() for g in gs) == sample_data.courses[code].enrollment()


def test_options_and_spanish_double(sample_data):
    m = SchedulingManager(sample_data, Settings())
    spanish = next(c for c in sample_data.courses.values() if c.is_spanish_5_credit())
    assert m.periods_needed(spanish) == 2
    off = Settings()
    off.spanish_double = False
    assert SchedulingManager(sample_data, off).periods_needed(spanish) == 1
    sch = Schedule()
    sec = Section(spanish)
    sch.add(sec)
    opts = m.options(sec, sch)
    assert opts == sorted(opts, key=lambda o: o.cost) and all(o.hard_ok for o in opts)
    assert len(m.options(sec, sch, include_invalid=True)) >= len(opts)
