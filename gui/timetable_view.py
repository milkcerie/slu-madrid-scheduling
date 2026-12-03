"""Timetable view (FR-15, FR-16): weekly grid, filters and the conflict panel.

Clicking a class opens the EditDialog (Director only).
"""
import re
import tkinter as tk
from tkinter import ttk

from slu_scheduler.models import DAY_NAMES
from slu_scheduler.models.timeslot import fmt, to_minutes

from .edit_dialog import EditDialog
from .style import BAD, CLASH, LOCKED, MUTED, NAVY, OK
from .views import heading, need_data

FILTERS = ("All classes", "Day", "Instructor", "Room", "Student", "Course", "Section")
HEAD_H, LEFT_W, PX_PER_MIN = 34, 90, 1.05


class TimetableView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        editable = app.user.can_edit()
        heading(self, "Review and edit" if editable else "Timetable",
                "Click a class to move it, change its room or lock it." if editable else
                "Your own timetable (read-only)." if not app.user.can_view_all() else
                "Read-only view. Use the filters to see one instructor, room, student or course.")
        if not need_data(self, app):
            return
        if app.schedule is None:
            ttk.Label(self, text="No schedule yet. Generate one first.", style="H2.TLabel").pack(anchor="w")
            return

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Show").pack(side="left")
        self.kind = tk.StringVar(value="All classes")
        kind_box = ttk.Combobox(bar, values=FILTERS, textvariable=self.kind, state="readonly", width=12)
        kind_box.pack(side="left", padx=6)
        self.value = ttk.Combobox(bar, state="readonly", width=32)
        self.value.pack(side="left")
        kind_box.bind("<<ComboboxSelected>>", lambda e: (self._fill_values(), self.draw()))
        self.value.bind("<<ComboboxSelected>>", lambda e: self.draw())
        for text, colour in (("Scheduled", OK), ("Student clash", CLASH), ("Conflict", BAD), ("Locked", LOCKED)):
            tk.Label(bar, text=text, bg=colour, padx=8, pady=2).pack(side="right", padx=3)
        if editable:
            ttk.Button(bar, text="Regenerate (keep locked)", command=self.regenerate).pack(side="right", padx=10)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        holder = ttk.Frame(body)
        holder.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(holder, bg="white", highlightthickness=0)
        ys = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        xs = ttk.Scrollbar(holder, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True)
        self._last_w = 0
        self.canvas.bind("<Configure>", self._resized)

        side = ttk.Frame(body, width=320, padding=(12, 0, 0, 0))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ttk.Label(side, text="Conflict report", style="H2.TLabel").pack(anchor="w")
        self.report = tk.Text(side, wrap="word", relief="flat", font=("Helvetica", 10), bg="white")
        self.report.pack(fill="both", expand=True, pady=6)
        for tag, colour in (("Conflict", BAD), ("Student clash", CLASH), ("Unscheduled", "#EEF2F6")):
            self.report.tag_configure(tag, background=colour)
        self.report.tag_configure("link", foreground=NAVY, underline=True)

        kind, value = app.user.start_filter()       # polymorphic: Faculty/Student start on their own timetable
        self.kind.set(kind)
        self._fill_values()
        if value and value in self.value.cget("values"):
            self.value.set(value)
        if not app.user.can_view_all():             # Student: locked to their own timetable
            kind_box.configure(state="disabled")
            self.value.configure(state="disabled")
        self.draw()

    # ------------------------------------------------------------------ filtering
    def _fill_values(self):
        ds, s = self.app.data, self.app.schedule
        values = {
            "All classes": [], "Day": [DAY_NAMES[d] for d in self.app.settings.days],
            "Instructor": sorted({x.instructor.name for x in s.sections if x.instructor}),
            "Room": sorted(r.room_id for r in ds.rooms), "Student": [st.name for st in ds.students],
            "Course": sorted({x.course.code for x in s.sections}),
            "Section": sorted(x.section_id() for x in s.sections if x.label)}[self.kind.get()]
        self.value.configure(values=values)
        self.value.set(values[0] if values else "")

    def visible_sections(self):
        s, kind, v = self.app.schedule, self.kind.get(), self.value.get()
        if kind == "Instructor":
            return s.by_instructor(v)
        if kind == "Room":
            return s.by_room(v)
        if kind == "Student":
            return s.by_student(v)
        if kind == "Course":
            return s.by_course(v)
        if kind == "Section":
            return [x for x in s.sections if x.section_id() == v]
        return list(s.sections)

    def visible_days(self):
        if self.kind.get() == "Day":
            return [d for d in self.app.settings.days if DAY_NAMES[d] == self.value.get()]
        return self.app.settings.days

    # ------------------------------------------------------------------ drawing
    def draw(self):
        c = self.canvas
        c.delete("all")
        periods = self.app.settings.periods
        days = self.visible_days()
        width = max(c.winfo_width(), 700)
        COL_W = max(150, (width - LEFT_W - 4) / max(1, len(days)))     # fill the available width
        day0 = to_minutes(periods[0].start) - 10
        y = lambda t: HEAD_H + (to_minutes(t) - day0) * PX_PER_MIN
        bottom = y(periods[-1].end) + 20
        for i, d in enumerate(days):
            x = LEFT_W + i * COL_W
            c.create_rectangle(x, 0, x + COL_W, HEAD_H, fill=NAVY, outline="white")
            c.create_text(x + COL_W / 2, HEAD_H / 2, text=DAY_NAMES[d], fill="white", font=("Helvetica", 11, "bold"))
        for p in periods:
            c.create_line(0, y(p.start), LEFT_W + len(days) * COL_W, y(p.start), fill="#E4E7EC")
            c.create_text(8, y(p.start) + 4, anchor="nw", fill=MUTED, font=("Helvetica", 9),
                          text=f"{p.pid}\n{fmt(p.start)}-{fmt(p.end)}")

        m = self.app.manager
        rows = m.conflicts(self.app.schedule)
        if not self.app.user.can_view_all():          # Student: never show other students' names
            me = re.compile(rf"\b{re.escape(self.app.user.name)}\b(?!\d)")
            rows = [r for r in rows if r.kind != "Student clash" or me.search(r.message)]
            rows = [r if r.kind != "Student clash" else
                    type(r)(r.kind, r.sections, "You have two classes at the same time: " + " and ".join(r.sections))
                    for r in rows]
        bad = {sid for r in rows if r.kind == "Conflict" for sid in r.sections}
        clash = {sid for r in rows if r.kind == "Student clash" for sid in r.sections}
        shown = [s for s in self.visible_sections() if s.is_placed()]
        for i, d in enumerate(days):
            blocks = sorted([(slot, s) for s in shown for slot in s.pattern.slots if slot.day == d],
                            key=lambda b: (to_minutes(b[0].start), b[1].section_id()))
            lanes = []                       # put overlapping classes side by side
            placed = []
            for slot, s in blocks:
                lane = next((k for k, end in enumerate(lanes) if end <= to_minutes(slot.start)), None)
                if lane is None:
                    lanes.append(0)
                    lane = len(lanes) - 1
                lanes[lane] = to_minutes(slot.end)
                placed.append((slot, s, lane))
            n = max(1, len(lanes))
            w = (COL_W - 6) / n
            for slot, s, lane in placed:
                sid = s.section_id()
                fill = LOCKED if s.locked else BAD if sid in bad else CLASH if sid in clash else OK
                x0 = LEFT_W + i * COL_W + 3 + lane * w
                tag = f"sec::{sid}"
                c.create_rectangle(x0, y(slot.start) + 1, x0 + w - 2, y(slot.end) - 1, fill=fill,
                                   outline="#98A2B3", tags=(tag,))
                short = sid.replace("MADR ", "") if w < 75 else sid      # narrow box: drop the prefix
                lines = [("🔒 " if s.locked else "") + short]
                if n <= 3:
                    lines.append(s.room.room_id if s.room else "no room")
                if n <= 2 and s.instructor:
                    lines.append(s.instructor.name)
                c.create_text(x0 + 5, y(slot.start) + 4, anchor="nw", text="\n".join(lines), width=w - 8,
                              font=("Helvetica", 9 if n > 2 else 10), tags=(tag,))
                c.tag_bind(tag, "<Button-1>", lambda e, sec=s: self.open_edit(sec))
        c.configure(scrollregion=(0, 0, LEFT_W + len(days) * COL_W + 10, bottom))
        if self.kind.get() != "All classes":         # only the problems of what is shown
            ids = {x.section_id() for x in self.visible_sections()}
            rows = [r for r in rows if ids & set(r.sections)]
        self._report(rows)

    def _resized(self, e):
        if abs(e.width - self._last_w) > 20:      # redraw only when the width really changed
            self._last_w = e.width
            self.draw()

    def _report(self, rows):
        t = self.report
        t.config(state="normal")
        t.delete("1.0", "end")
        if not rows:
            t.insert("end", "No conflicts. Every section is placed.")
        for r in rows:
            t.insert("end", f" {r.kind} ", (r.kind,))
            t.insert("end", f"  {r.message}\n\n")
        t.config(state="disabled")

    # ------------------------------------------------------------------ actions
    def open_edit(self, section):
        if not self.app.user.can_edit():
            return
        EditDialog(self, self.app, section, on_done=self.changed)

    def changed(self):
        self.app.set_schedule(self.app.schedule, saved=False)
        self.draw()

    def regenerate(self):
        m = self.app.manager
        new = m.generate(self.app.schedule.name, self.app.user, previous=self.app.schedule)
        self.app.db.save_schedule(new, self.app.settings)
        self.app.set_schedule(new, saved=True)
        self.draw()
