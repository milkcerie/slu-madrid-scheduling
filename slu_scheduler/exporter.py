"""ExcelExporter: writes the final timetable to .xlsx (FR-20).

Sheets: Master timetable, Weekly grid, one sheet per instructor, one per classroom,
M1-M2 groups, and Conflicts & unscheduled.
"""
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import DAY_NAMES, Schedule, Section
from .models.timeslot import fmt, to_minutes
from .scheduling_manager import SchedulingManager

HEADER = PatternFill("solid", fgColor="003DA5")   # SLU blue
WHITE_BOLD = Font(bold=True, color="FFFFFF")


def sheet_name(text: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "", text)[:31] or "Sheet"
    name, n = base, 2
    while name in used:
        name = f"{base[:28]}~{n}"
        n += 1
    used.add(name)
    return name


class ExcelExporter:
    def __init__(self, manager: SchedulingManager):
        self.manager = manager
        self.periods = manager.settings.periods
        self.days = manager.settings.days

    def export(self, schedule: Schedule, path: str) -> str:
        wb = Workbook()
        wb.remove(wb.active)
        used = set()
        self._master(wb.create_sheet(sheet_name("Master timetable", used)), schedule.sections)
        self._grid(wb.create_sheet(sheet_name("Weekly grid", used)), schedule.placed(), "All classes")
        for name in sorted({s.instructor.name for s in schedule.sections if s.instructor}):
            self._grid(wb.create_sheet(sheet_name(name, used)), schedule.by_instructor(name), f"Instructor: {name}")
        for room in sorted(self.manager.data.rooms, key=lambda r: r.room_id):
            self._grid(wb.create_sheet(sheet_name(room.room_id, used)), schedule.by_room(room.room_id),
                       f"Classroom: {room.room_id} ({room.capacity} seats)")
        self._groups(wb.create_sheet(sheet_name("M1-M2 groups", used)), schedule)
        self._conflicts(wb.create_sheet(sheet_name("Conflicts & unscheduled", used)), schedule)
        wb.save(path)
        return path

    def export_one(self, schedule: Schedule, title: str, sections: list[Section], path: str) -> str:
        """One person's / room's timetable (what a Faculty member usually exports)."""
        wb = Workbook()
        wb.remove(wb.active)
        self._master(wb.create_sheet("Classes"), sections)
        self._grid(wb.create_sheet("Weekly grid"), [s for s in sections if s.is_placed()], title)
        wb.save(path)
        return path

    # ------------------------------------------------------------------ sheets
    @staticmethod
    def _table(ws, header, rows, widths=None):
        ws.append(header)
        for c in ws[ws.max_row]:
            c.fill, c.font = HEADER, WHITE_BOLD
        for r in rows:
            ws.append(r)
        ws.freeze_panes = ws.cell(row=2, column=1)
        for i, h in enumerate(header, 1):
            longest = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if r[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, min(longest + 2, 60))

    def _master(self, ws, sections):
        rows = []
        for s in sorted(sections, key=lambda s: s.section_id()):
            rows.append([s.section_id(), s.course.name, s.instructor.name if s.instructor else "",
                         s.pattern.label() if s.pattern else "UNSCHEDULED",
                         s.room.room_id if s.room else "", s.size(), "Yes" if s.locked else ""])
        self._table(ws, ["Section", "Course", "Instructor", "When", "Room", "Students", "Locked"], rows)

    def _period_row(self, slot) -> int:
        """Grid row of the period a slot starts in (slots off the grid go in the period they overlap)."""
        for i, p in enumerate(self.periods):
            if to_minutes(p.start) <= to_minutes(slot.start) < to_minutes(p.end) + 10:
                return i
        return len(self.periods) - 1

    def _grid(self, ws, sections, title):
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Period"] + [DAY_NAMES[d] for d in self.days])
        for c in ws[2]:
            c.fill, c.font = HEADER, WHITE_BOLD
        cells = {}
        for s in sections:
            if not s.is_placed():
                continue
            for slot in s.pattern.slots:
                first = self._period_row(slot)
                last = max(first, max(i for i, p in enumerate(self.periods) if to_minutes(p.start) < to_minutes(slot.end)))
                for i in range(first, last + 1):
                    text = f"{s.section_id()}\n{s.instructor.name if s.instructor else ''}\n{s.room.room_id if s.room else ''}"
                    if (fmt(slot.start), fmt(slot.end)) != (fmt(self.periods[i].start), fmt(self.periods[i].end)):
                        text += f"\n{fmt(slot.start)}-{fmt(slot.end)}"
                    cells.setdefault((i, slot.day), []).append(text)
        for i, p in enumerate(self.periods):
            ws.append([f"{p.pid} {fmt(p.start)}-{fmt(p.end)}"] + ["\n\n".join(cells.get((i, d), [])) for d in self.days])
        ws.column_dimensions["A"].width = 18
        for col in range(2, len(self.days) + 2):
            ws.column_dimensions[get_column_letter(col)].width = 26
        for row in ws.iter_rows(min_row=3):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")

    def _groups(self, ws, schedule):
        rows = [[s.course.code, s.label, s.pattern.label() if s.pattern else "UNSCHEDULED", st.name]
                for s in schedule.sections if s.label for st in s.students]
        self._table(ws, ["Course", "Group", "When", "Student"], rows or [["", "", "", "No course was split"]])

    def _conflicts(self, ws, schedule):
        rows = [[r.kind, ", ".join(r.sections), r.message] for r in self.manager.conflicts(schedule)]
        self._table(ws, ["Type", "Sections", "Details"], rows or [["", "", "No conflicts"]], {3: 110})
