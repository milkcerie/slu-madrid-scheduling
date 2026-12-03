"""Domain model. One class per box in the Lucid 'Class Diagram (Domain)' page."""
from .timeslot import DAYS, DAY_NAMES, MeetingPattern, TimeSlot
from .person import Director, Faculty, Person, Role, Student
from .classroom import Classroom
from .course import Course, Section
from .schedule import Schedule

__all__ = ["DAYS", "DAY_NAMES", "TimeSlot", "MeetingPattern", "Person", "Director", "Faculty", "Role",
           "Classroom", "Student", "Course", "Section", "Schedule"]
