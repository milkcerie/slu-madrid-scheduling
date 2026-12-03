"""The workflow screens (except the timetable, which has its own file)."""
import os
from datetime import datetime, time
from tkinter import filedialog, messagebox, simpledialog, ttk
import tkinter as tk

from slu_scheduler.auth_service import AuthError
from slu_scheduler.exporter import ExcelExporter
from slu_scheduler.importer import ExcelImporter
from slu_scheduler.models import Classroom, Role
from slu_scheduler.settings import SPLIT_POLICIES, Period

from .style import SEVERITY_COLOURS

SAMPLE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sample_data")


def heading(parent, title, subtitle=""):
    ttk.Label(parent, text=title, style="Title.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(parent, text=subtitle, style="Muted.TLabel", wraplength=1000, justify="left").pack(anchor="w", pady=(2, 12))


def make_tree(parent, columns, widths, height=12):
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
    for c, w in zip(columns, widths):
        tree.heading(c, text=c)
        tree.column(c, width=w, anchor="w", stretch=(w == widths[-1]))
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="left", fill="y")
    return frame, tree


def need_data(parent, app) -> bool:
    if app.data is None:
        ttk.Label(parent, text="Import the Excel files first (step 1).", style="H2.TLabel").pack(anchor="w", pady=20)
        return False
    return True


# ---------------------------------------------------------------------- 1. Import (FR-01..05)
class ImportView(ttk.Frame):
    paths: list[str] = []          # files chosen in this session (shared by all ImportView instances)

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Import data",
                "Choose the enrollment workbook (Final Enrollment, Teacher Availability, Class Periods) and the "
                "classroom file. Sheets are recognised automatically. The files are only read, never changed.")
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="Choose Excel files…", style="Primary.TButton", command=self.choose).pack(side="left")
        ttk.Button(bar, text="Load sample data", command=self.sample).pack(side="left", padx=8)
        ttk.Button(bar, text="Clear files", command=self.clear).pack(side="left")
        self.show_info = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Show info rows", variable=self.show_info, command=self.refresh).pack(side="right")

        self.files = tk.Text(self, height=5, relief="flat", font=("Helvetica", 10))
        self.files.pack(fill="x")
        self.summary = ttk.Label(self, text="", style="H2.TLabel")
        self.summary.pack(anchor="w", pady=(12, 4))
        frame, self.tree = make_tree(self, ("Severity", "Area", "Item", "Problem"), (90, 110, 230, 700), 16)
        frame.pack(fill="both", expand=True)
        for sev, colour in SEVERITY_COLOURS.items():
            self.tree.tag_configure(sev, background=colour)
        self.footer = ttk.Label(self, text="", style="Muted.TLabel")
        self.footer.pack(anchor="w", pady=6)
        self.refresh()

    def choose(self):
        picked = filedialog.askopenfilenames(title="Choose Excel files", filetypes=[("Excel", "*.xlsx")])
        if picked:
            self.load(list(ImportView.paths) + list(picked))

    def sample(self):
        self.load([os.path.join(SAMPLE_DIR, f) for f in sorted(os.listdir(SAMPLE_DIR)) if f.endswith(".xlsx")])

    def clear(self):
        ImportView.paths = []
        self.files.delete("1.0", "end")

    def load(self, paths):
        imp = ExcelImporter(self.app.settings)
        lines = []
        try:
            for p in paths:
                lines += [f"{os.path.basename(p)}:  {x}" for x in imp.add_file(p)]
        except Exception as e:      # bad or locked file
            messagebox.showerror("Import failed", str(e))
            return
        ImportView.paths = paths
        data = imp.build()
        self.app.db.save_dataset(data)
        self.app.db.save_settings(self.app.settings)
        self.app.previous = self.app.schedule       # locked classes survive the re-import (FR-18)
        self.app.data = data
        self.app.schedule = None
        self.files.delete("1.0", "end")
        self.files.insert("end", "\n".join(lines))
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        if self.app.data is None:
            self.summary.config(text="Nothing imported yet.")
            return
        ds = self.app.data
        self.summary.config(text=ds.summary())
        order = {"Error": 0, "Warning": 1, "Info": 2}
        for i in sorted(ds.issues, key=lambda i: order[i.severity]):
            if i.severity == "Info" and not self.show_info.get():
                continue
            self.tree.insert("", "end", values=(i.severity, i.area, i.item, i.message), tags=(i.severity,))
        n_err = len(ds.errors())
        self.footer.config(text=(f"{n_err} error(s): the courses involved will be listed as unscheduled until fixed."
                                 if n_err else "No errors. You can generate the schedule."))


# ---------------------------------------------------------------------- 2. Rooms, time slots, rules (FR-04, 06, 08)
class RulesView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Rooms, time slots and rules",
                "All classes use these periods (Mon-Thu). Anything outside 08:00-20:30 is rejected.")
        cols = ttk.Frame(self)
        cols.pack(fill="both", expand=True)
        left, right = ttk.Frame(cols), ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True, padx=(0, 20))
        right.pack(side="left", fill="both", expand=True)

        # periods
        ttk.Label(left, text="Time slots", style="H2.TLabel").pack(anchor="w")
        f, self.periods = make_tree(left, ("Period", "Start", "End"), (80, 100, 100), 8)
        f.pack(fill="x", pady=4)
        self.periods.bind("<<TreeviewSelect>>", self._pick_period)
        row = ttk.Frame(left)
        row.pack(anchor="w")
        self.p_start, self.p_end = ttk.Entry(row, width=8), ttk.Entry(row, width=8)
        ttk.Label(row, text="Start").pack(side="left")
        self.p_start.pack(side="left", padx=4)
        ttk.Label(row, text="End").pack(side="left")
        self.p_end.pack(side="left", padx=4)
        ttk.Button(row, text="Update", command=self.update_period).pack(side="left", padx=2)
        ttk.Button(row, text="Add", command=self.add_period).pack(side="left", padx=2)
        ttk.Button(row, text="Remove", command=self.remove_period).pack(side="left", padx=2)

        # rules
        ttk.Label(left, text="M1 / M2 split", style="H2.TLabel").pack(anchor="w", pady=(18, 4))
        r = ttk.Frame(left)
        r.pack(anchor="w")
        ttk.Label(r, text="Split courses with more than").pack(side="left")
        self.limit = tk.IntVar(value=app.settings.split_limit)
        ttk.Spinbox(r, from_=2, to=200, width=5, textvariable=self.limit).pack(side="left", padx=4)
        ttk.Label(r, text="students, policy").pack(side="left")
        self.policy = tk.StringVar(value=app.settings.split_policy)
        ttk.Combobox(r, values=SPLIT_POLICIES, textvariable=self.policy, width=15, state="readonly").pack(side="left", padx=4)
        self.double = tk.BooleanVar(value=app.settings.spanish_double)
        ttk.Checkbutton(left, text="5-credit Spanish courses meet two periods in a row",
                        variable=self.double).pack(anchor="w", pady=6)
        ttk.Button(left, text="Save rules", style="Primary.TButton", command=self.save_rules).pack(anchor="w", pady=6)
        self.msg = ttk.Label(left, text="", style="Muted.TLabel")
        self.msg.pack(anchor="w")

        # classrooms
        ttk.Label(right, text="Classrooms", style="H2.TLabel").pack(anchor="w")
        f, self.rooms = make_tree(right, ("Room", "Capacity"), (160, 100), 12)
        f.pack(fill="x", pady=4)
        self.rooms.bind("<<TreeviewSelect>>", self._pick_room)
        rr = ttk.Frame(right)
        rr.pack(anchor="w")
        self.r_id, self.r_cap = ttk.Entry(rr, width=14), ttk.Entry(rr, width=6)
        ttk.Label(rr, text="Room").pack(side="left")
        self.r_id.pack(side="left", padx=4)
        ttk.Label(rr, text="Seats").pack(side="left")
        self.r_cap.pack(side="left", padx=4)
        ttk.Button(rr, text="Add / update", command=self.save_room).pack(side="left", padx=2)
        ttk.Button(rr, text="Delete", command=self.delete_room).pack(side="left", padx=2)
        self.refresh()

    def refresh(self):
        self.periods.delete(*self.periods.get_children())
        for p in self.app.settings.periods:
            self.periods.insert("", "end", iid=p.pid, values=(p.pid, p.start.strftime("%H:%M"), p.end.strftime("%H:%M")))
        self.rooms.delete(*self.rooms.get_children())
        for r in sorted(self.app.data.rooms if self.app.data else [], key=lambda r: r.room_id):
            self.rooms.insert("", "end", iid=r.room_id, values=(r.room_id, r.capacity))

    def _pick_period(self, _):
        sel = self.periods.selection()
        if sel:
            _, a, b = self.periods.item(sel[0], "values")
            for e, v in ((self.p_start, a), (self.p_end, b)):
                e.delete(0, "end")
                e.insert(0, v)

    def _pick_room(self, _):
        sel = self.rooms.selection()
        if sel:
            rid, cap = self.rooms.item(sel[0], "values")
            for e, v in ((self.r_id, rid), (self.r_cap, cap)):
                e.delete(0, "end")
                e.insert(0, v)

    def _set_periods(self, times):
        times.sort()
        try:
            self.app.settings.set_periods([Period(f"P{i + 1}", a, b) for i, (a, b) in enumerate(times)])
        except ValueError as e:
            messagebox.showerror("Time slots", str(e))
            return
        self.app.db.save_settings(self.app.settings)
        self.refresh()

    def _entry_times(self):
        try:
            return time.fromisoformat(self.p_start.get().zfill(5)), time.fromisoformat(self.p_end.get().zfill(5))
        except ValueError:
            messagebox.showerror("Time slots", "Use HH:MM, e.g. 09:30.")
            return None

    def update_period(self):
        sel, t = self.periods.selection(), self._entry_times()
        if sel and t:
            self._set_periods([t if p.pid == sel[0] else (p.start, p.end) for p in self.app.settings.periods])

    def add_period(self):
        t = self._entry_times()
        if t:
            self._set_periods([(p.start, p.end) for p in self.app.settings.periods] + [t])

    def remove_period(self):
        sel = self.periods.selection()
        if sel:
            self._set_periods([(p.start, p.end) for p in self.app.settings.periods if p.pid != sel[0]])

    def save_rules(self):
        try:
            self.app.settings.set_split(int(self.limit.get()), self.policy.get())
        except (ValueError, tk.TclError) as e:
            messagebox.showerror("Rules", str(e))
            return
        self.app.settings.spanish_double = self.double.get()
        self.app.db.save_settings(self.app.settings)
        self.msg.config(text="Saved. Generate again to apply the new rules.")

    def save_room(self):
        if self.app.data is None:
            messagebox.showinfo("Classrooms", "Import the data first.")
            return
        try:
            room = Classroom(self.r_id.get(), int(self.r_cap.get()))
        except ValueError as e:
            messagebox.showerror("Classrooms", str(e) if "capacity" in str(e) else "Seats must be a whole number.")
            return
        old = self.app.data.room(room.room_id)
        if old:
            old.capacity = room.capacity
        else:
            self.app.data.rooms.append(room)
        self.app.db.save_rooms(self.app.data.rooms)
        self.refresh()

    def delete_room(self):
        sel = self.rooms.selection()
        if sel and self.app.data:
            self.app.data.rooms = [r for r in self.app.data.rooms if r.room_id != sel[0]]
            self.app.db.save_rooms(self.app.data.rooms)
            self.refresh()


# ---------------------------------------------------------------------- 3. Generate (FR-09, FR-14, FR-18, FR-19)
class GenerateView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Generate schedule",
                "Places every section in a time pattern and the smallest free room that fits, without breaking any "
                "hard rule. Locked classes stay where they are. Each run is stored as a version in the database.")
        if not need_data(self, app):
            return
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Generate schedule", style="Primary.TButton", command=self.generate).pack(side="left")
        ttk.Button(bar, text="Review timetable →", command=self.review).pack(side="left", padx=8)
        self.chips = ttk.Frame(self)
        self.chips.pack(fill="x", pady=12)
        f, self.tree = make_tree(self, ("Type", "Sections", "Details"), (120, 200, 800), 18)
        f.pack(fill="both", expand=True)
        self.tree.tag_configure("Conflict", background="#FFD9D6")
        self.tree.tag_configure("Student clash", background="#FFF1C2")
        self.tree.tag_configure("Unscheduled", background="#EEF2F6")
        self.refresh()

    def generate(self):
        m = self.app.manager
        name = datetime.now().strftime("Generated %d %b %H:%M")
        previous = self.app.schedule or getattr(self.app, "previous", None)
        schedule = m.generate(name, self.app.user, previous)
        self.app.db.save_schedule(schedule, self.app.settings)      # 'store saved schedule' in the sequence diagram
        self.app.seen_version = self.app.db.latest_schedule_id()
        self.app.set_schedule(schedule, saved=True)
        self.refresh()

    def review(self):
        from .timetable_view import TimetableView
        self.app.show(TimetableView)

    def refresh(self):
        for w in self.chips.winfo_children():
            w.destroy()
        self.tree.delete(*self.tree.get_children())
        if self.app.schedule is None:
            ttk.Label(self.chips, text="No schedule generated yet.", style="Muted.TLabel").pack(side="left")
            return
        m = self.app.manager
        st = m.stats(self.app.schedule)
        for text, colour in ((f"{st['scheduled']} scheduled", "#DDEBFF"), (f"{st['conflicts']} conflicts", "#FFD9D6"),
                             (f"{st['student_clashes']} student clashes", "#FFF1C2"),
                             (f"{st['unscheduled']} unscheduled", "#EEF2F6")):
            tk.Label(self.chips, text=text, bg=colour, padx=12, pady=5, font=("Helvetica", 11, "bold")).pack(side="left", padx=(0, 8))
        for r in m.conflicts(self.app.schedule):
            self.tree.insert("", "end", values=(r.kind, ", ".join(r.sections), r.message), tags=(r.kind,))


# ---------------------------------------------------------------------- 5. Export (FR-20)
class ExportView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Export to Excel",
                "Full workbook: master timetable, weekly grid, one sheet per instructor and per classroom, "
                "M1/M2 groups and the conflict report. Or export a single timetable.")
        if not need_data(self, app):
            return
        if app.schedule is None:
            ttk.Label(self, text="Generate or open a schedule first.", style="H2.TLabel").pack(anchor="w")
            return
        everything = app.user.can_view_all()          # Student: only their own timetable
        if everything:
            ttk.Button(self, text="Export full workbook…", style="Primary.TButton",
                       command=self.export_all).pack(anchor="w")
        ttk.Label(self, text="One timetable", style="H2.TLabel").pack(anchor="w", pady=(24, 6))
        row = ttk.Frame(self)
        row.pack(anchor="w")
        self.kind = tk.StringVar(value="Instructor")
        kind_box = ttk.Combobox(row, values=("Instructor", "Room", "Student") if everything else ("Student",),
                                textvariable=self.kind, state="readonly" if everything else "disabled", width=12)
        kind_box.pack(side="left")
        self.value = ttk.Combobox(row, width=30, state="readonly")
        self.value.pack(side="left", padx=6)
        kind_box.bind("<<ComboboxSelected>>", lambda e: self._fill())
        ttk.Button(row, text="Export…", command=self.export_one).pack(side="left")
        kind, value = app.user.start_filter()          # polymorphic: Faculty -> own name, Student -> own name
        if kind in ("Instructor", "Student"):
            self.kind.set(kind)
        self._fill()
        if value:
            self.value.set(value)
        if not everything:
            self.value.configure(state="disabled")
        self.msg = ttk.Label(self, text="", style="Muted.TLabel")
        self.msg.pack(anchor="w", pady=10)

    def _fill(self):
        ds = self.app.data
        values = {"Instructor": sorted(ds.faculty), "Room": sorted(r.room_id for r in ds.rooms),
                  "Student": [s.name for s in ds.students]}[self.kind.get()]
        self.value.configure(values=values)
        self.value.set(values[0] if values else "")

    def _ask(self, default):
        return filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=default, filetypes=[("Excel", "*.xlsx")])

    def export_all(self):
        path = self._ask("SLU_Madrid_Schedule.xlsx")
        if path:
            try:
                ExcelExporter(self.app.manager).export(self.app.schedule, path)
            except PermissionError:
                messagebox.showerror("Export", f"{path} is open in another program. Close it and try again.")
                return
            self.msg.config(text=f"Saved {path}")

    def export_one(self):
        kind, value = self.kind.get(), self.value.get()
        s = self.app.schedule
        sections = {"Instructor": s.by_instructor, "Room": s.by_room, "Student": s.by_student}[kind](value)
        path = self._ask(f"Timetable_{value.replace(' ', '_')}.xlsx")
        if path:
            try:
                ExcelExporter(self.app.manager).export_one(s, f"{kind}: {value}", sections, path)
            except PermissionError:
                messagebox.showerror("Export", f"{path} is open in another program. Close it and try again.")
                return
            self.msg.config(text=f"Saved {path}")


# ---------------------------------------------------------------------- Saved versions (FR-19)
class VersionsView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Saved versions", "Every generated or saved schedule is kept in scheduler.db and can be reopened.")
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Save current schedule as…", style="Primary.TButton", command=self.save).pack(side="left")
        ttk.Button(bar, text="Open selected", command=self.open).pack(side="left", padx=8)
        ttk.Button(bar, text="Delete selected", command=self.delete).pack(side="left")
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="left", padx=8)
        f, self.tree = make_tree(self, ("ID", "Name", "Author", "Saved"), (60, 320, 200, 200), 20)
        f.pack(fill="both", expand=True)
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for row in self.app.db.list_schedules():
            self.tree.insert("", "end", iid=str(row[0]), values=row)

    def save(self):
        if self.app.schedule is None:
            messagebox.showinfo("Save", "There is no schedule to save yet.")
            return
        latest = self.app.db.latest_schedule_id()
        if latest > self.app.seen_version:
            row = next(r for r in self.app.db.list_schedules() if r[0] == latest)
            if not messagebox.askyesno("Someone else saved", f"{row[2] or 'Another user'} saved '{row[1]}' at {row[3]} "
                                       "after you opened this schedule.\n\nYour schedule will be saved as a NEW "
                                       "version (theirs is kept). Continue?"):
                return
        name = simpledialog.askstring("Save version", "Name for this version:", parent=self)
        if name:
            self.app.schedule.name = name
            self.app.schedule.created_by = self.app.user
            self.app.db.save_schedule(self.app.schedule, self.app.settings)
            self.app.seen_version = self.app.db.latest_schedule_id()
            self.app.set_schedule(self.app.schedule, saved=True)
            self.refresh()

    def open(self):
        sel = self.tree.selection()
        if sel and self.app.data:
            schedule, settings = self.app.db.load_schedule(int(sel[0]), self.app.data)
            self.app.seen_version = self.app.db.latest_schedule_id()
            self.app.settings = settings
            self.app.set_schedule(schedule, saved=True)
            from .timetable_view import TimetableView
            self.app.show(TimetableView)

    def delete(self):
        sel = self.tree.selection()
        if sel and messagebox.askyesno("Delete", "Delete this saved version?"):
            self.app.db.delete_schedule(int(sel[0]))
            self.refresh()


# ---------------------------------------------------------------------- Users (FR-21)
class UsersView(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        heading(self, "Users", "Director = full access. Faculty = read-only, all timetables. "
                "Student = read-only, own timetable only (name must match the enrollment sheet).")
        f, self.tree = make_tree(self, ("Name", "E-mail", "Role"), (240, 280, 120), 10)
        f.pack(fill="x")
        ttk.Button(self, text="Delete selected", command=self.delete).pack(anchor="w", pady=6)
        ttk.Label(self, text="Register a new account", style="H2.TLabel").pack(anchor="w", pady=(14, 4))
        form = ttk.Frame(self)
        form.pack(anchor="w")
        self.entries = {}
        for i, label in enumerate(("Name", "E-mail", "Password")):
            ttk.Label(form, text=label).grid(row=i, column=0, sticky="w", pady=3)
            e = ttk.Entry(form, width=36, show="•" if label == "Password" else "")
            e.grid(row=i, column=1, sticky="w", padx=6)
            self.entries[label] = e
        self.role = tk.StringVar(value="Faculty")
        ttk.Label(form, text="Role").grid(row=3, column=0, sticky="w")
        ttk.Combobox(form, values=("Faculty", "Student", "Director"), textvariable=self.role, state="readonly",
                     width=12).grid(row=3, column=1, sticky="w", padx=6)
        ttk.Button(self, text="Register", style="Primary.TButton", command=self.register).pack(anchor="w", pady=10)
        self.msg = ttk.Label(self, text="", style="Muted.TLabel")
        self.msg.pack(anchor="w")
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for p in self.app.db.list_users():
            self.tree.insert("", "end", iid=p.email, values=(p.name, p.email, p.role.value.title()))

    def register(self):
        role = Role[self.role.get().upper()]
        name = self.entries["Name"].get().strip()
        if role == Role.STUDENT and self.app.data and name not in {s.name for s in self.app.data.students}:
            self.msg.config(text=f"'{name}' is not in the enrollment data. Use the exact name from the sheet.")
            return
        try:
            p = self.app.auth.register(self.entries["Name"].get(), self.entries["E-mail"].get(),
                                       self.entries["Password"].get(), role)
        except AuthError as e:
            self.msg.config(text=str(e))
            return
        for e in self.entries.values():
            e.delete(0, "end")
        self.msg.config(text=f"Registered {p.display_name()}.")
        self.refresh()

    def delete(self):
        sel = self.tree.selection()
        if not sel:
            return
        if sel[0] == self.app.user.email:
            messagebox.showinfo("Users", "You cannot delete your own account while logged in.")
            return
        if messagebox.askyesno("Delete", f"Delete the account {sel[0]}?"):
            self.app.db.delete_user(sel[0])
            self.refresh()
