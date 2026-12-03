"""Importer, database, authentication and export."""
from datetime import datetime, timedelta

import openpyxl
import pytest

from slu_scheduler.auth_service import AuthError, AuthService, ITERATIONS
from slu_scheduler.database import Database
from slu_scheduler.exporter import ExcelExporter, sheet_name
from slu_scheduler.importer import ExcelImporter, parse_availability, split_course
from slu_scheduler.models import Role
from slu_scheduler.scheduling_manager import SchedulingManager
from slu_scheduler.settings import Settings

P = Settings().periods


# ---------------------------------------------------------------- importer (FR-01..05)
def test_split_course_cleans_names():
    assert split_course("MADR 1004 Intermediate Spanish (Ii)") == ("MADR 1004", "Intermediate Spanish (II)")
    assert split_course("UMN Global Identity") == (None, "UMN Global Identity")


@pytest.mark.parametrize("text,days,first_start", [
    ("M/W 1st or second period", ["M", "W"], "09:30"),
    ("T/TH 9:30-10:50", ["T", "Th"], "09:30"),
    ("anytime M/W after 12:00", ["M", "W"], "12:00"),
])
def test_parse_availability(text, days, first_start):
    opt = parse_availability(text, P)
    assert opt.problem is None
    assert sorted({w.day for w in opt.windows}) == sorted(days)
    assert min(w.start for w in opt.windows).strftime("%H:%M") == first_start


def test_parse_availability_unreadable():
    assert parse_availability("ask me later", P).problem


def test_sample_import_counts(sample_data):
    ds = sample_data
    assert (len(ds.courses), len(ds.students), len(ds.faculty), len(ds.rooms)) == (33, 77, 19, 8)
    assert len(ds.errors()) == 2
    assert all(e.item == "UC3M 13205" for e in ds.errors())
    assert ds.courses["MADR 1004"].name.endswith("(II)")
    assert "errors" in ds.summary()


def test_import_rejects_non_excel(tmp_path):
    bad = tmp_path / "x.xlsx"
    bad.write_text("not excel")
    with pytest.raises(Exception):
        ExcelImporter().add_file(str(bad))


def test_import_unknown_workbook_is_rejected(tmp_path):
    p = tmp_path / "other.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["hello", "world"])
    wb.save(p)
    with pytest.raises(ValueError, match="No enrollment"):
        ExcelImporter().add_file(str(p))


# ---------------------------------------------------------------- auth (FR-21, FR-22, NFR-11)
@pytest.fixture
def auth(tmp_path):
    return AuthService(Database(str(tmp_path / "t.db")))


def test_first_account_must_be_director(auth):
    assert auth.needs_first_director()
    with pytest.raises(AuthError):
        auth.register("F", "f@slu.edu", "password1", Role.FACULTY)
    d = auth.register("Dee", "dee@slu.edu", "password1", Role.DIRECTOR)
    assert d.password_hash != b"password1" and len(d.salt) == 16 and ITERATIONS == 100_000
    with pytest.raises(AuthError):                     # nobody logged in -> cannot register
        auth.register("F", "f@slu.edu", "password1", Role.FACULTY)
    auth.login("dee@slu.edu", "password1")
    f = auth.register("Fay", "f@slu.edu", "password2", Role.FACULTY)
    assert not f.can_edit()


@pytest.mark.parametrize("name,email,pw", [("", "a@b.co", "password1"), ("A", "nope", "password1"),
                                           ("A", "a@b.co", "short")])
def test_register_validation(auth, name, email, pw):
    with pytest.raises(AuthError):
        auth.register(name, email, pw, Role.DIRECTOR)


def test_duplicate_email(auth):
    auth.register("Dee", "dee@slu.edu", "password1", Role.DIRECTOR)
    auth.login("dee@slu.edu", "password1")
    with pytest.raises(AuthError):
        auth.register("Dee 2", "DEE@slu.edu", "password1", Role.FACULTY)


def test_lockout_after_five_wrong_passwords(auth):
    auth.register("Dee", "dee@slu.edu", "password1", Role.DIRECTOR)
    now = datetime(2026, 12, 4, 10, 0)
    for i in range(4):
        with pytest.raises(AuthError, match="attempt"):
            auth.login("dee@slu.edu", "wrong", now)
    with pytest.raises(AuthError, match="locked for 15 minutes"):
        auth.login("dee@slu.edu", "wrong", now)
    with pytest.raises(AuthError, match="Try again"):          # even the right password is refused
        auth.login("dee@slu.edu", "password1", now + timedelta(minutes=14))
    assert auth.login("dee@slu.edu", "password1", now + timedelta(minutes=16)).name == "Dee"
    with pytest.raises(AuthError):
        auth.login("nobody@slu.edu", "x")
    auth.logout()
    assert auth.current is None


# ---------------------------------------------------------------- database (FR-19)
def test_database_round_trip(tmp_path, sample_data):
    db = Database(str(tmp_path / "s.db"))
    s = Settings()
    s.set_split(30, "balanced")
    db.save_settings(s)
    db.save_dataset(sample_data)
    ds = db.load_dataset()
    assert len(ds.courses) == 33 and len(ds.students) == 77 and len(ds.rooms) == 8
    assert db.load_settings().split_policy == "balanced"

    m = SchedulingManager(ds, s)
    sch = m.generate("v1")
    sch.sections[0].locked = True
    vid = db.save_schedule(sch, s)
    assert db.list_schedules()[0][:2] == (vid, "v1")
    back, settings = db.load_schedule(vid, ds)
    assert [(x.section_id(), x.pattern, x.room.room_id if x.room else None, x.locked) for x in back.sections] == \
           [(x.section_id(), x.pattern, x.room.room_id if x.room else None, x.locked) for x in sch.sections]
    assert settings.split_policy == "balanced"
    db.delete_schedule(vid)
    assert db.list_schedules() == []
    with pytest.raises(KeyError):
        db.load_schedule(vid, ds)
    db.close()


def test_users_in_database(tmp_path):
    db = Database(str(tmp_path / "u.db"))
    auth = AuthService(db)
    auth.register("Dee", "dee@slu.edu", "password1", Role.DIRECTOR)
    assert [u.name for u in db.list_users()] == ["Dee"]
    db.delete_user("dee@slu.edu")
    assert db.count_users() == 0


# ---------------------------------------------------------------- export (FR-20)
def test_full_export(tmp_path, sample_data):
    m = SchedulingManager(sample_data, Settings())
    sch = m.generate()
    path = ExcelExporter(m).export(sch, str(tmp_path / "out.xlsx"))
    wb = openpyxl.load_workbook(path)
    names = wb.sheetnames
    assert names[0] == "Master timetable" and "Weekly grid" in names and "Conflicts & unscheduled" in names
    assert len(names) == 2 + 19 + 8 + 2                       # + one per instructor and per room
    one = ExcelExporter(m).export_one(sch, "Carlos", sch.by_instructor("Carlos Colón"), str(tmp_path / "one.xlsx"))
    assert openpyxl.load_workbook(one).sheetnames == ["Classes", "Weekly grid"]


def test_sheet_name_is_safe_and_unique():
    used = set()
    a = sheet_name("A/B:C*?" + "x" * 40, used)
    b = sheet_name("A/B:C*?" + "x" * 40, used)
    assert len(a) <= 31 and a != b and not set("/:*?[]\\") & set(a)


# ---------------------------------------------------------------- third role + several users at once
def test_student_account_sees_only_own_timetable(tmp_path, sample_data):
    db = Database(str(tmp_path / "st.db"))
    auth = AuthService(db)
    auth.register("Dee", "dee@slu.edu", "password1", Role.DIRECTOR)
    auth.login("dee@slu.edu", "password1")
    name = sample_data.students[0].name
    auth.register(name, "stu@slu.edu", "password1", Role.STUDENT)
    stu = AuthService(db).login("stu@slu.edu", "password1")
    assert stu.role == Role.STUDENT and not stu.can_edit() and not stu.can_view_all()
    assert stu.start_filter() == ("Student", name)
    sch = SchedulingManager(sample_data, Settings()).generate("v1")
    mine = stu.visible_sections(sch)
    assert mine and len(mine) < len(sch.sections)
    assert all(any(st.name == name for st in x.students) for x in mine)
    assert stu.sections(sch) == mine
    db.close()


def test_two_users_share_one_database(tmp_path, sample_data):
    path = str(tmp_path / "shared.db")
    a, b = Database(path), Database(path)          # two app windows on the same file
    assert a.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert a.latest_schedule_id() == 0
    s = Settings()
    a.save_dataset(sample_data)
    seen_by_b = b.latest_schedule_id()
    v1 = a.save_schedule(SchedulingManager(sample_data, s).generate("from A"), s)
    assert b.latest_schedule_id() == v1 > seen_by_b      # B notices A saved meanwhile
    v2 = b.save_schedule(SchedulingManager(b.load_dataset(), s).generate("from B"), s)
    assert v2 > v1 and len(a.list_schedules()) == 2       # nothing overwritten
    a.close(); b.close()
