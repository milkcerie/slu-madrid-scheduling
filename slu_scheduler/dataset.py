"""Everything that was imported: courses, faculty, students, classrooms and the validation report."""
from dataclasses import dataclass

from .models import Classroom, Course, Faculty, Student

SEVERITIES = ("Error", "Warning", "Info")


@dataclass
class ValidationIssue:
    severity: str      # Error (course cannot be scheduled) / Warning / Info
    area: str          # Courses, Students, Availability, Classrooms ...
    item: str          # the course code, student, room or row involved (NFR-06)
    message: str


class Dataset:
    def __init__(self):
        self.courses: dict[str, Course] = {}
        self.faculty: dict[str, Faculty] = {}
        self.students: list[Student] = []
        self.rooms: list[Classroom] = []
        self.issues: list[ValidationIssue] = []
        self.availability_text: dict[str, list[str]] = {}   # course code -> original option texts

    def add_issue(self, severity: str, area: str, item: str, message: str) -> None:
        self.issues.append(ValidationIssue(severity, area, str(item), message))

    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "Error"]

    def room(self, room_id: str) -> Classroom | None:
        return next((r for r in self.rooms if r.room_id == room_id), None)

    def faculty_for(self, name: str) -> Faculty:
        """Returns the Faculty object for an instructor name, creating it the first time."""
        name = " ".join(name.split())
        if name not in self.faculty:
            self.faculty[name] = Faculty(name)
        return self.faculty[name]

    def schedulable_courses(self) -> list[Course]:
        """Courses that have students; courses with no instructor are kept so they show as unscheduled."""
        return [c for c in self.courses.values() if c.enrollment() > 0]

    def summary(self) -> str:
        n = {s: sum(1 for i in self.issues if i.severity == s) for s in SEVERITIES}
        return (f"{len(self.courses)} courses, {len(self.students)} students, {len(self.faculty)} instructors, "
                f"{len(self.rooms)} rooms - {n['Error']} errors, {n['Warning']} warnings, {n['Info']} info")
