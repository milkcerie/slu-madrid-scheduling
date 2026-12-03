"""ExcelImporter: reads the director's spreadsheets and checks them (FR-01 to FR-06).

Sheets are recognised by their content, so they can come in one workbook or several:
  - enrollment:   a header row with 'Course 1', 'Course 2', ... (+ 'Full Course List' / 'Credits')
  - availability: rows like  'MADR 1001' | ': BEGINNING SPANISH (I)' | instructor | option 1 | option 2
  - periods:      a column of times like '9:30-10:50'
  - classrooms:   a header row with 'Room' and 'Capacity'
The source files are opened read-only and never modified (NFR-04).
Same cleaning rules as data-cleaning/clean_enrollment.py.
"""
import re
from datetime import time

import openpyxl

from .dataset import Dataset
from .models import DAYS, Classroom, Course, MeetingPattern, Student, TimeSlot
from .models.timeslot import fmt
from .settings import CLOSE, Period, Settings

CODE = re.compile(r"^\s*([A-Z][A-Z0-9]{1,4}\s+\d{3,5}[A-Z]?)\b\s*[:\-]?\s*(.*)$", re.I)
ROMAN = re.compile(r"\((i{1,3}|iv|v|vi{0,3})\)", re.I)
ORDINAL = {"1ST": 1, "FIRST": 1, "2ND": 2, "SECOND": 2, "3RD": 3, "THIRD": 3,
           "4TH": 4, "FOURTH": 4, "5TH": 5, "FIFTH": 5, "6TH": 6, "SIXTH": 6, "7TH": 7, "SEVENTH": 7}
TIME_RANGE = re.compile(r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})")


def clean(v) -> str:
    """Trims and collapses spaces; None -> ''."""
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def parse_time(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


def split_course(raw: str) -> tuple[str | None, str]:
    """'MADR 1004 Intermediate Spanish (Ii)' -> ('MADR 1004', 'Intermediate Spanish (II)')."""
    s = clean(raw)
    m = CODE.match(s)
    if not m:
        return None, s
    code = re.sub(r"\s+", " ", m.group(1).upper())
    title = re.sub(r"\s*\(esp\)", "", m.group(2).strip(" :"), flags=re.I)
    title = ROMAN.sub(lambda r: "(" + r.group(1).upper() + ")", title)
    return code, title


class AvailabilityOption:
    """The result of reading one free-text availability option (FR-03)."""

    def __init__(self, text: str):
        self.text = text
        self.days: list[str] = []
        self.windows: list[TimeSlot] = []
        self.preferred: list[TimeSlot] = []
        self.in_a_row = False
        self.single_range = False       # 'Tuesdays 14:00-15:20' style: one day, one exact time
        self.problem: str | None = None  # could not be read -> needs manual entry
        self.notes: list[str] = []


def parse_days(up: str) -> list[str]:
    days = set()
    for word in re.findall(r"\b(MONDAYS?|TUESDAYS?|WEDNESDAYS?|THURSDAYS?)\b", up):
        days.add({"MO": "M", "TU": "T", "WE": "W", "TH": "Th"}[word[:2]])
    if not days:
        m = re.search(r"\b((?:M|T|W|TH)(?:/(?:M|T|W|TH))+)\b", up)
        if m:
            for part in m.group(1).split("/"):
                days.add("Th" if part == "TH" else part)
    return [d for d in DAYS if d in days]


def parse_availability(text: str, periods: list[Period]) -> AvailabilityOption:
    """Turns e.g. 'M/W 1st or second period' or 'T/TH after 12:30' into time windows."""
    opt = AvailabilityOption(text)
    up = text.upper()
    opt.days = parse_days(up)
    if not opt.days:
        opt.days = list(DAYS)
        opt.notes.append("no day given, so any day")
    day_start, day_end = periods[0].start, periods[-1].end
    ords = [ORDINAL[w] for w in re.findall(r"\b(" + "|".join(ORDINAL) + r")\b", up)]
    rng = TIME_RANGE.search(up)
    after = re.search(r"AFTER\s+(\d{1,2}:\d{2})", up)

    if "PREFER" in up:                       # 'any time T/TH, prefers second period'
        spans = [(day_start, day_end)]
        opt.preferred = [TimeSlot(d, periods[n - 1].start, periods[n - 1].end)
                         for d in opt.days for n in ords if n <= len(periods)]
    elif ords:                               # '1st or second period'
        spans = [(periods[n - 1].start, periods[n - 1].end) for n in ords if n <= len(periods)]
    elif rng:                                # '9:30-12:20'
        spans = [(parse_time(rng.group(1)), parse_time(rng.group(2)))]
        opt.single_range = len(opt.days) == 1
    elif after:                              # 'after 12:30'
        spans = [(parse_time(after.group(1)), CLOSE)]
    elif "ANY" in up:                        # 'anytime M/W'
        spans = [(day_start, day_end)]
    else:
        opt.problem = f"Could not read the availability '{text}'. Enter it by hand."
        return opt

    for d in opt.days:
        for a, b in spans:
            opt.windows.append(TimeSlot(d, a, b))
    opt.in_a_row = "IN A ROW" in up
    if "MUSEUM" in up:
        opt.notes.append("off-site (museum)")
    return opt


class ExcelImporter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._enrollment = None
        self._availability = None
        self._periods = None
        self._rooms = None

    # ------------------------------------------------------------ reading files
    def add_file(self, path: str) -> list[str]:
        """Opens one .xlsx (read-only) and remembers which kinds of sheet it contains."""
        wb = openpyxl.load_workbook(path, read_only=True, data_only=False)
        found = []
        for ws in wb.worksheets:
            rows = [tuple(clean(c) for c in r) for r in ws.iter_rows(values_only=True)]
            rows = [r for r in rows if any(r)]
            kind = self._detect(rows)
            if kind:
                setattr(self, "_" + kind, rows)
                found.append(f"{ws.title} -> {kind}")
        wb.close()
        if not found:
            raise ValueError(f"No enrollment, availability, period or classroom sheet found in {path}")
        return found

    @staticmethod
    def _detect(rows) -> str | None:
        text = [" ".join(r).upper() for r in rows[:5]]
        if any("COURSE 1" in t for t in text):
            return "enrollment"
        if any("ROOM" in t and "CAPACITY" in t for t in text):
            return "rooms"
        if sum(1 for r in rows if len(r) > 1 and CODE.match(r[0]) and r[1].startswith(":")) >= 3:
            return "availability"
        if sum(1 for r in rows if r and TIME_RANGE.fullmatch(r[0].replace(" ", ""))) >= 3:
            return "periods"
        return None

    # ------------------------------------------------------------ building the dataset
    def build(self) -> Dataset:
        ds = Dataset()
        if self._periods:
            self._read_periods(ds)
        if self._enrollment:
            self._read_catalog(ds)
        else:
            ds.add_issue("Error", "Files", "Enrollment", "No student enrollment sheet loaded.")
        if self._availability:
            self._read_availability(ds)
        else:
            ds.add_issue("Error", "Files", "Availability", "No instructor availability sheet loaded.")
        if self._enrollment:
            self._read_students(ds)
        if self._rooms:
            self._read_rooms(ds)
        else:
            ds.add_issue("Error", "Files", "Classrooms", "No classrooms loaded. Load the classroom file before generating.")
        self._validate(ds)
        return ds

    def _read_periods(self, ds: Dataset) -> None:
        periods = []
        for r in self._periods:
            v = r[0].replace(" ", "")
            if TIME_RANGE.fullmatch(v):
                a, b = v.split("-")
                periods.append(Period(f"P{len(periods) + 1}", parse_time(a), parse_time(b)))
        try:
            self.settings.set_periods(periods)
        except ValueError as e:
            ds.add_issue("Error", "Periods", "Class Periods", str(e))

    def _read_catalog(self, ds: Dataset) -> None:
        header = next(i for i, r in enumerate(self._enrollment) if "COURSE 1" in " ".join(r).upper())
        cols = [c.upper() for c in self._enrollment[header]]
        list_col = next((i for i, c in enumerate(cols) if "COURSE LIST" in c), None)
        if list_col is None:
            return
        for r in self._enrollment[header + 1:]:
            if len(r) <= list_col or not r[list_col]:
                continue
            code, title = split_course(r[list_col])
            if code is None:
                code = "NOCODE-" + re.sub(r"\W+", "-", title.upper()).strip("-")
                ds.add_issue("Warning", "Courses", title, f"Course has no course code. Gave it the code {code}.")
            credits = int(float(r[list_col + 1])) if len(r) > list_col + 1 and r[list_col + 1] else None
            ds.courses[code] = Course(code, title, credits)

    def _read_availability(self, ds: Dataset) -> None:
        for r in self._availability:
            if not r or not CODE.match(r[0]):
                continue
            code = split_course(r[0])[0]
            title = r[1].lstrip(": ").strip().title() if len(r) > 1 else ""
            course = ds.courses.get(code)
            if course is None:
                course = ds.courses[code] = Course(code, title)
                ds.add_issue("Warning", "Courses", code, "In the availability sheet but not in the course list.")
            elif title and course.name.upper() != title.upper():
                ds.add_issue("Info", "Courses", code, f"Name differs between sheets ('{course.name}' vs '{title}').")
            name = r[2] if len(r) > 2 else ""
            if not name:
                continue
            fac = ds.faculty_for(name)
            course.instructor = fac
            fac.courses.append(course)
            texts = [t for t in r[3:5] if t]
            ds.availability_text[code] = texts
            self._apply_availability(ds, course, texts)

    def _apply_availability(self, ds: Dataset, course: Course, texts: list[str]) -> None:
        periods = self.settings.periods
        fac = course.instructor
        if not texts:
            ds.add_issue("Warning", "Availability", course.code,
                         f"No availability given for {fac.name}. Assumed any time Mon-Thu; ask the director.")
            return
        opts = [parse_availability(t, periods) for t in texts]
        for o in opts:
            if o.problem:
                ds.add_issue("Error", "Availability", course.code, o.problem)
                continue
            for w in o.windows:
                fac.add_availability(course.code, w)
            course.preferred += o.preferred
            if o.in_a_row:
                course.needs_double = True
                ds.add_issue("Info", "Availability", course.code, f"'{o.text}': meets two periods in a row.")
            for w in o.windows[:1]:
                on_grid = any(p.start == w.start for p in periods) and any(p.end == w.end for p in periods)
                if TIME_RANGE.search(o.text) and not on_grid and not o.single_range:
                    ds.add_issue("Warning", "Availability", course.code,
                                 f"'{o.text}' does not line up with the standard periods. Only periods fully inside it are used.")
        # Two options on two different single days, each with an exact time (Art at the Prado):
        # read as one weekly pattern that uses both meetings.
        if len(opts) >= 2 and all(o.single_range and not o.problem for o in opts) \
                and len({o.days[0] for o in opts}) == len(opts):
            slots = [o.windows[0] for o in opts]
            code = "+".join(f"{s.day}-{fmt(s.start)}" for s in slots)
            course.fixed_pattern = MeetingPattern(code, slots)
            ds.add_issue("Warning", "Availability", course.code,
                         f"Options '{' / '.join(texts)}' are on different days, so they are read as one class "
                         f"meeting at both times ({course.fixed_pattern.label()}). Confirm with the director.")

    def _read_students(self, ds: Dataset) -> None:
        header = next(i for i, r in enumerate(self._enrollment) if "COURSE 1" in " ".join(r).upper())
        cols = [c.upper() for c in self._enrollment[header]]
        course_cols = [i for i, c in enumerate(cols) if re.fullmatch(r"COURSE \d+", c)]
        seen = set()
        for row_no, r in enumerate(self._enrollment[header + 1:], start=header + 2):
            name = r[0] if r else ""
            if not name or CODE.match(name):
                continue
            if name in seen:
                ds.add_issue("Warning", "Students", name, f"Listed twice (row {row_no}). Second row ignored.")
                continue
            seen.add(name)
            st = Student(name)
            values = [r[i] if i < len(r) else "" for i in course_cols]
            filled = [i for i, v in enumerate(values) if v]
            if filled and len(filled) != filled[-1] + 1:
                ds.add_issue("Info", "Students", name, "Empty course cell between filled ones.")
            for v in values:
                if not v:
                    continue
                code, title = split_course(v)
                if code is None:
                    code = next((c for c, crs in ds.courses.items() if crs.name.upper() == title.upper()), None)
                if ROMAN.search(v) and ROMAN.search(v).group(1) != ROMAN.search(v).group(1).upper():
                    ds.add_issue("Info", "Students", name, f"'{v}' has a lower-case roman numeral; matched by code.")
                course = ds.courses.get(code) if code else None
                if course is None:
                    code = code or title
                    course = ds.courses[code] = Course(code, title)
                    ds.add_issue("Error", "Courses", code,
                                 f"'{v}' (taken by {name}) is not in the course list or availability sheet.")
                if course in st.courses:
                    ds.add_issue("Warning", "Students", name, f"Registered twice for {code}. Duplicate removed.")
                    continue
                st.courses.append(course)
                course.students.append(st)
            if not st.courses:
                ds.add_issue("Warning", "Students", name, "Student has no courses.")
            elif len(st.courses) >= 5:
                ds.add_issue("Info", "Students", name, f"Takes {len(st.courses)} courses.")
            ds.students.append(st)

    def _read_rooms(self, ds: Dataset) -> None:
        header = next(i for i, r in enumerate(self._rooms) if "ROOM" in " ".join(r).upper())
        cols = [c.upper() for c in self._rooms[header]]
        rc, cc = cols.index("ROOM"), next(i for i, c in enumerate(cols) if c.startswith("CAPACITY"))
        for row_no, r in enumerate(self._rooms[header + 1:], start=header + 2):
            if len(r) <= cc or not r[rc]:
                continue
            try:
                cap = int(float(r[cc]))
                ds.rooms.append(Classroom(r[rc], cap))
            except ValueError:
                ds.add_issue("Error", "Classrooms", r[rc], f"Row {row_no}: capacity '{r[cc]}' must be a positive number.")

    def _validate(self, ds: Dataset) -> None:
        for c in ds.courses.values():
            if c.enrollment() and c.instructor is None:
                ds.add_issue("Error", "Courses", c.code,
                             f"{c.enrollment()} student(s) registered but no instructor. It cannot be scheduled.")
            if c.enrollment() == 0:
                ds.add_issue("Info", "Courses", c.code, "No students registered, so it is not scheduled.")
            if c.is_spanish_5_credit() and c.enrollment():
                ds.add_issue("Info", "Courses", c.code, "5-credit Spanish course: meets two periods in a row.")
            if c.needs_split(self.settings.split_limit):
                ds.add_issue("Info", "Courses", c.code,
                             f"{c.enrollment()} students (over {self.settings.split_limit}): will be split into M1 and M2.")
        if ds.rooms:
            biggest = max(r.capacity for r in ds.rooms)
            for c in ds.courses.values():
                size = c.enrollment() if not c.needs_split(self.settings.split_limit) else -(-c.enrollment() // 2)
                if size > biggest:
                    ds.add_issue("Error", "Classrooms", c.code, f"{size} students, but the biggest room seats {biggest}.")
        for name, fac in ds.faculty.items():
            if len([c for c in fac.courses if c.enrollment()]) > 1:
                ds.add_issue("Info", "Instructors", name,
                             f"Teaches {', '.join(c.code for c in fac.courses if c.enrollment())}; they must not overlap.")


def load(paths: list[str], settings: Settings | None = None) -> Dataset:
    """Convenience: import several files at once."""
    imp = ExcelImporter(settings)
    for p in paths:
        imp.add_file(p)
    return imp.build()
