"""Database: the local SQLite file scheduler.db (FR-19, NFR-02, NFR-05).

Stores users, the imported data, rooms, settings and every saved schedule version.
Each save runs in one transaction ('with self.conn:' commits, or rolls back on error),
and foreign keys are switched on.

Several people can use the same database at once (e.g. scheduler.db in a shared folder,
started with  python main.py \\server\share\scheduler.db). WAL mode lets readers work
while someone writes, the 10 s timeout waits instead of failing when the file is busy,
and saving never overwrites: every save is a new version (see latest_schedule_id()).
"""
import json
import sqlite3
from datetime import datetime, time

from .dataset import Dataset, ValidationIssue
from .models import Classroom, Course, Director, Faculty, MeetingPattern, Person, Role, Schedule, Section, Student, TimeSlot
from .settings import Settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, role TEXT NOT NULL,
    password_hash BLOB NOT NULL, salt BLOB NOT NULL, failed_attempts INTEGER DEFAULT 0, locked_until TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS courses (
    code TEXT PRIMARY KEY, name TEXT, credits INTEGER, instructor TEXT,
    needs_double INTEGER DEFAULT 0, fixed_pattern TEXT, preferred TEXT);
CREATE TABLE IF NOT EXISTS availability (
    course_code TEXT NOT NULL REFERENCES courses(code) ON DELETE CASCADE,
    day TEXT NOT NULL, start TEXT NOT NULL, end_ TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS students (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS enrollments (
    student TEXT NOT NULL REFERENCES students(name) ON DELETE CASCADE,
    course_code TEXT NOT NULL REFERENCES courses(code) ON DELETE CASCADE,
    PRIMARY KEY (student, course_code));
CREATE TABLE IF NOT EXISTS rooms (room_id TEXT PRIMARY KEY, capacity INTEGER NOT NULL CHECK (capacity > 0));
CREATE TABLE IF NOT EXISTS issues (severity TEXT, area TEXT, item TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS schedule_versions (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, author TEXT, created_at TEXT NOT NULL, settings TEXT);
CREATE TABLE IF NOT EXISTS placements (
    version_id INTEGER NOT NULL REFERENCES schedule_versions(id) ON DELETE CASCADE,
    course_code TEXT NOT NULL, label TEXT NOT NULL, pattern_code TEXT, slots TEXT,
    room_id TEXT, locked INTEGER DEFAULT 0, reason TEXT, students TEXT NOT NULL);
"""


def _slots_to_json(slots: list[TimeSlot]) -> str:
    return json.dumps([[s.day, s.start.isoformat("minutes"), s.end.isoformat("minutes")] for s in slots])


def _slots_from_json(text: str | None) -> list[TimeSlot]:
    return [TimeSlot(d, time.fromisoformat(a), time.fromisoformat(b)) for d, a, b in json.loads(text or "[]")]


class Database:
    def __init__(self, path: str = "scheduler.db"):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------------ users (FR-21, FR-22)
    def count_users(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def save_user(self, p: Person) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO users (name, email, role, password_hash, salt, failed_attempts, locked_until)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(email) DO UPDATE SET name=excluded.name, role=excluded.role,
                     password_hash=excluded.password_hash, salt=excluded.salt,
                     failed_attempts=excluded.failed_attempts, locked_until=excluded.locked_until""",
                (p.name, p.email, p.role.value, p.password_hash, p.salt, p.failed_attempts,
                 p.locked_until.isoformat() if p.locked_until else None))

    def get_user(self, email: str) -> Person | None:
        row = self.conn.execute("SELECT name, email, role, password_hash, salt, failed_attempts, locked_until "
                                "FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
        return self._person(row) if row else None

    def list_users(self) -> list[Person]:
        rows = self.conn.execute("SELECT name, email, role, password_hash, salt, failed_attempts, locked_until "
                                 "FROM users ORDER BY role, name").fetchall()
        return [self._person(r) for r in rows]

    def delete_user(self, email: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM users WHERE email = ?", (email,))

    @staticmethod
    def _person(row) -> Person:
        name, email, role, pw, salt, fails, locked = row
        p = {Role.DIRECTOR.value: Director, Role.FACULTY.value: Faculty, Role.STUDENT.value: Student}[role](name, email)
        p.password_hash, p.salt, p.failed_attempts = pw, salt, fails
        p.locked_until = datetime.fromisoformat(locked) if locked else None
        return p

    # ------------------------------------------------------------------ settings
    def save_settings(self, settings: Settings) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings VALUES ('rules', ?)", (json.dumps(settings.to_dict()),))

    def load_settings(self) -> Settings:
        row = self.conn.execute("SELECT value FROM settings WHERE key = 'rules'").fetchone()
        return Settings.from_dict(json.loads(row[0])) if row else Settings()

    # ------------------------------------------------------------------ imported data
    def save_dataset(self, ds: Dataset) -> None:
        """Replaces the stored data with a newly imported dataset, all in one transaction."""
        with self.conn:
            for table in ("enrollments", "availability", "students", "courses", "rooms", "issues"):
                self.conn.execute(f"DELETE FROM {table}")
            for c in ds.courses.values():
                self.conn.execute("INSERT INTO courses VALUES (?, ?, ?, ?, ?, ?, ?)", (
                    c.code, c.name, c.credits, c.instructor.name if c.instructor else None, int(c.needs_double),
                    json.dumps([c.fixed_pattern.code, json.loads(_slots_to_json(c.fixed_pattern.slots))])
                    if c.fixed_pattern else None, _slots_to_json(c.preferred)))
                if c.instructor:
                    for w in c.instructor.availability.get(c.code, []):
                        self.conn.execute("INSERT INTO availability VALUES (?, ?, ?, ?)",
                                          (c.code, w.day, w.start.isoformat("minutes"), w.end.isoformat("minutes")))
            for st in ds.students:
                self.conn.execute("INSERT INTO students VALUES (?)", (st.name,))
                for c in st.courses:
                    self.conn.execute("INSERT INTO enrollments VALUES (?, ?)", (st.name, c.code))
            for r in ds.rooms:
                self.conn.execute("INSERT INTO rooms VALUES (?, ?)", (r.room_id, r.capacity))
            for i in ds.issues:
                self.conn.execute("INSERT INTO issues VALUES (?, ?, ?, ?)", (i.severity, i.area, i.item, i.message))

    def save_rooms(self, rooms: list[Classroom]) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM rooms")
            for r in rooms:
                self.conn.execute("INSERT INTO rooms VALUES (?, ?)", (r.room_id, r.capacity))

    def load_dataset(self) -> Dataset | None:
        if self.conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0:
            return None
        ds = Dataset()
        for code, name, credits, instr, double, fixed, pref in self.conn.execute("SELECT * FROM courses"):
            c = Course(code, name, credits)
            c.needs_double = bool(double)
            c.preferred = _slots_from_json(pref)
            if fixed:
                fcode, slots = json.loads(fixed)
                c.fixed_pattern = MeetingPattern(fcode, _slots_from_json(json.dumps(slots)))
            if instr:
                c.instructor = ds.faculty_for(instr)
                c.instructor.courses.append(c)
            ds.courses[code] = c
        for code, day, a, b in self.conn.execute("SELECT * FROM availability"):
            ds.courses[code].instructor.add_availability(code, TimeSlot(day, time.fromisoformat(a), time.fromisoformat(b)))
        students = {name: Student(name) for (name,) in self.conn.execute("SELECT name FROM students ORDER BY rowid")}
        for name, code in self.conn.execute("SELECT student, course_code FROM enrollments ORDER BY rowid"):
            students[name].courses.append(ds.courses[code])
            ds.courses[code].students.append(students[name])
        ds.students = list(students.values())
        ds.rooms = [Classroom(r, cap) for r, cap in self.conn.execute("SELECT room_id, capacity FROM rooms")]
        ds.issues = [ValidationIssue(*row) for row in self.conn.execute("SELECT * FROM issues")]
        return ds

    # ------------------------------------------------------------------ schedule versions (FR-19)
    def save_schedule(self, schedule: Schedule, settings: Settings) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO schedule_versions (name, author, created_at, settings) VALUES (?, ?, ?, ?)",
                (schedule.name, schedule.created_by.name if schedule.created_by else None,
                 datetime.now().isoformat(timespec="seconds"), json.dumps(settings.to_dict())))
            vid = cur.lastrowid
            for s in schedule.sections:
                self.conn.execute("INSERT INTO placements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    vid, s.course.code, s.label, s.pattern.code if s.pattern else None,
                    _slots_to_json(s.pattern.slots) if s.pattern else None, s.room.room_id if s.room else None,
                    int(s.locked), schedule.reasons.get(s.section_id()), json.dumps([st.name for st in s.students])))
        schedule.schedule_id = vid
        return vid

    def latest_schedule_id(self) -> int:
        """Id of the newest saved version (0 if none). Used to notice when another user saved meanwhile."""
        return self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM schedule_versions").fetchone()[0]

    def list_schedules(self) -> list[tuple]:
        """(id, name, author, created_at) newest first."""
        return self.conn.execute("SELECT id, name, author, created_at FROM schedule_versions ORDER BY id DESC").fetchall()

    def load_schedule(self, version_id: int, ds: Dataset) -> tuple[Schedule, Settings]:
        row = self.conn.execute("SELECT name, author, created_at, settings FROM schedule_versions WHERE id = ?",
                                (version_id,)).fetchone()
        if row is None:
            raise KeyError(f"No saved schedule with id {version_id}")
        schedule = Schedule(row[0], None, version_id)
        schedule.created_at = datetime.fromisoformat(row[2])
        author = row[1]
        schedule.created_by = next((u for u in self.list_users() if u.name == author), None)
        students = {st.name: st for st in ds.students}
        for code, label, pcode, slots, room, locked, reason, names in self.conn.execute(
                "SELECT course_code, label, pattern_code, slots, room_id, locked, reason, students "
                "FROM placements WHERE version_id = ? ORDER BY rowid", (version_id,)):
            course = ds.courses.get(code)
            if course is None:
                continue
            sec = Section(course, label, [students[n] for n in json.loads(names) if n in students])
            if pcode:
                sec.pattern = MeetingPattern(pcode, _slots_from_json(slots))
                sec.room = ds.room(room) if room else None
            sec.locked = bool(locked)
            if reason:
                schedule.reasons[sec.section_id()] = reason
            schedule.add(sec)
        return schedule, Settings.from_dict(json.loads(row[3] or "{}"))

    def delete_schedule(self, version_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM schedule_versions WHERE id = ?", (version_id,))
