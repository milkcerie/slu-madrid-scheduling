from datetime import datetime, time, timedelta

import pytest

from slu_scheduler.models import Classroom, Course, Director, Faculty, MeetingPattern, Person, Role, Schedule, Section, Student, TimeSlot
from slu_scheduler.settings import Settings, Period

from conftest import slot


def test_timeslot_overlap_and_contains():
    a = slot("M", (9, 30), (10, 50))
    assert a.overlaps(slot("M", (10, 0), (11, 0)))
    assert not a.overlaps(slot("M", (10, 50), (12, 0)))      # touching is not overlapping
    assert not a.overlaps(slot("T", (9, 30), (10, 50)))      # other day
    assert slot("M", (9, 0), (12, 0)).contains(a)
    assert not a.contains(slot("M", (9, 0), (12, 0)))


def test_timeslot_rejects_bad_input():
    with pytest.raises(ValueError):
        TimeSlot("F", time(9), time(10))
    with pytest.raises(ValueError):
        TimeSlot("M", time(10), time(9))


def test_meeting_pattern_label_and_hours():
    p = Settings().pattern(["M", "W"], 0)
    assert p.code == "MW-P1"
    assert p.label() == "Mon/Wed 09:30-10:50"
    assert p.within_hours(time(8), time(20, 30))
    assert not p.within_hours(time(10), time(20, 30))
    assert p == MeetingPattern("other", list(p.slots))       # equal if same slots
    mixed = MeetingPattern("x", [slot("T", (14, 0), (15, 20)), slot("Th", (16, 0), (17, 20))])
    assert "+" in mixed.label()
    with pytest.raises(ValueError):
        MeetingPattern("empty", [])


def test_double_period_pattern():
    p = Settings().pattern(["T", "Th"], 0, 2)
    assert p.code == "TTh-P1P2"
    assert p.slots[0].end == time(12, 20)


def test_person_is_abstract_and_roles():
    with pytest.raises(TypeError):
        Person("x")                                         # abstract class
    d, f = Director("Dee", "D@X.com"), Faculty("Fay")
    assert d.can_edit() and d.can_manage_users() and d.role == Role.DIRECTOR
    assert not f.can_edit() and f.role == Role.FACULTY
    assert d.email == "d@x.com"
    assert d.display_name() == "Dee (Director)"
    assert not d.has_account()
    d.locked_until = datetime.now() + timedelta(minutes=1)
    assert d.is_locked()


def test_faculty_availability_merges_and_checks():
    f = Faculty("Fay")
    f.add_availability("C1", slot("M", (9, 30), (10, 50)))
    f.add_availability("C1", slot("M", (11, 0), (12, 20)))   # touching -> merged
    assert f.availability["C1"] == [slot("M", (9, 30), (12, 20))]
    s = Settings()
    assert not f.is_available(s.pattern(["M", "W"], 0), "C1")   # no Wednesday window
    f.add_availability("C1", slot("W", (9, 30), (10, 50)))
    assert f.is_available(s.pattern(["M", "W"], 0), "C1")
    assert f.is_available(s.pattern(["T", "Th"], 3), "OTHER")   # no availability given = any time


def test_course_section_and_schedule(tiny):
    c = tiny.courses["MADR 1000"]
    assert c.enrollment() == 3 and not c.needs_split(30) and c.needs_split(2)
    sec = Section(c)
    assert sec.section_id() == "MADR 1000" and sec.size() == 3 and not sec.is_placed()
    assert "unscheduled" in repr(sec)
    m1 = Section(c, "M1", c.students[:1])
    assert m1.section_id() == "MADR 1000 M1"
    sch = Schedule("t")
    sch.add(sec)
    assert sch.unscheduled == [sec]
    p = Settings().pattern(["M", "W"], 0)
    sch.move(sec, p, tiny.rooms[1])
    assert sch.placed() == [sec] and sch.find("MADR 1000") is sec
    assert sch.by_room("Big") == [sec] and sch.by_instructor("Ana Ruiz") == [sec]
    assert sch.by_student("Student 1") == [sec] and sch.by_course("MADR 1000") == [sec]
    assert tiny.faculty["Ana Ruiz"].sections(sch) == [sec]
    assert c.students[0].sections(sch) == [sec]
    sch.remove(sec)
    assert sch.sections == []


def test_classroom():
    r = Classroom("R", 10, [slot("M", (9, 0), (10, 0))])
    assert r.fits(10) and not r.fits(11)
    assert not r.is_available(Settings().pattern(["M", "W"], 0))
    assert r.is_available(Settings().pattern(["T", "Th"], 0))
    with pytest.raises(ValueError):
        Classroom("Bad", 0)


def test_settings_validation_and_round_trip():
    s = Settings()
    with pytest.raises(ValueError):
        s.set_periods([Period("P1", time(7, 0), time(8, 0))])     # before 08:00
    with pytest.raises(ValueError):
        s.set_split(1, "alphabetical")
    with pytest.raises(ValueError):
        s.set_split(20, "random")
    s.set_split(20, "balanced")
    s.spanish_double = False
    back = Settings.from_dict(s.to_dict())
    assert (back.split_limit, back.split_policy, back.spanish_double) == (20, "balanced", False)
    assert len(back.periods) == 7 and back.period_of(time(9, 30)).pid == "P1"
