import os
import sys
from datetime import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from slu_scheduler.dataset import Dataset  # noqa: E402
from slu_scheduler.importer import ExcelImporter  # noqa: E402
from slu_scheduler.models import Classroom, Course, Faculty, Schedule, Section, Student, TimeSlot  # noqa: E402
from slu_scheduler.settings import Settings  # noqa: E402

SAMPLE = os.path.join(ROOT, "sample_data")


@pytest.fixture(scope="session")
def sample_paths():
    return [os.path.join(SAMPLE, f) for f in sorted(os.listdir(SAMPLE)) if f.endswith(".xlsx")]


@pytest.fixture
def sample_data(sample_paths):
    imp = ExcelImporter(Settings())
    for p in sample_paths:
        imp.add_file(p)
    return imp.build()


@pytest.fixture
def tiny():
    """A small hand-made dataset: 2 instructors, 3 courses, 2 rooms, 4 students."""
    ds = Dataset()
    ana, ben = ds.faculty_for("Ana Ruiz"), ds.faculty_for("Ben Lee")
    students = [Student(f"Student {i}") for i in range(1, 5)]
    ds.students = students
    for code, who, studs in (("MADR 1000", ana, students[:3]), ("MADR 2000", ana, students[2:]),
                             ("MADR 3000", ben, students[:2])):
        c = Course(code, code + " title", 3, who)
        c.students = list(studs)
        for st in studs:
            st.courses.append(c)
        who.courses.append(c)
        ds.courses[code] = c
    ds.rooms = [Classroom("Small", 2), Classroom("Big", 10)]
    return ds


def slot(day, a, b):
    return TimeSlot(day, time(*a), time(*b))
