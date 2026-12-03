"""MainWindow: the 'App (GUI)' lifeline of the sequence diagram.

It owns the Database, the AuthService and the current data/schedule, and shows one
view at a time from the workflow sidebar. Faculty and Students (read-only) only get
Timetable and Export. Any unexpected error in a button handler is caught by
report_callback_exception: it is written to scheduler_errors.log and shown in a message box,
so the app never just closes.
"""
import logging
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk

from slu_scheduler.auth_service import AuthService
from slu_scheduler.database import Database
from slu_scheduler.models import Person, Schedule
from slu_scheduler.scheduling_manager import SchedulingManager

from .login_window import LoginWindow
from .style import apply_style
from .timetable_view import TimetableView
from .views import ExportView, GenerateView, ImportView, RulesView, UsersView, VersionsView

DIRECTOR_STEPS = [("1  Import data", ImportView), ("2  Rooms, time slots & rules", RulesView),
                  ("3  Generate schedule", GenerateView), ("4  Review and edit", TimetableView),
                  ("5  Export to Excel", ExportView), ("Saved versions", VersionsView), ("Users", UsersView)]
FACULTY_STEPS = [("Timetable", TimetableView), ("Export to Excel", ExportView)]


class MainWindow(tk.Tk):
    def __init__(self, db_path: str = "scheduler.db"):
        super().__init__()
        self.title("SLU Madrid - Faculty Course Scheduling")
        self.geometry("1400x860")
        self.minsize(1100, 700)
        apply_style(self)
        try:
            self.db = Database(db_path)
        except sqlite3.Error as e:
            messagebox.showerror("Database", f"Could not open the database {db_path}:\n{e}")
            raise SystemExit(1)
        self.auth = AuthService(self.db)
        self.settings = self.db.load_settings()
        self.data = self.db.load_dataset()
        self.schedule: Schedule | None = None
        self.previous: Schedule | None = None     # schedule from before a re-import (keeps locks)
        self.saved = True
        versions = self.db.list_schedules()
        if self.data and versions:
            self.schedule, self.settings = self.db.load_schedule(versions[0][0], self.data)
        self.seen_version = self.db.latest_schedule_id()   # newest version this window knows about
        self.user: Person | None = None
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.show_login()

    def report_callback_exception(self, exc, val, tb):
        """Tkinter calls this for any exception raised inside a button/menu handler."""
        logging.getLogger("slu").error("Unexpected error", exc_info=(exc, val, tb))
        if isinstance(val, sqlite3.OperationalError) and "locked" in str(val):
            msg = "Another user is saving right now. Please try again in a moment."
        elif isinstance(val, PermissionError):
            msg = f"The file is open in another program (e.g. Excel). Close it and try again.\n\n{val}"
        else:
            msg = f"Something went wrong: {val}\n\nDetails were written to scheduler_errors.log."
        messagebox.showerror("Error", msg)

    # ------------------------------------------------------------------ helpers used by the views
    @property
    def manager(self) -> SchedulingManager | None:
        return SchedulingManager(self.data, self.settings) if self.data else None

    def set_schedule(self, schedule: Schedule, saved: bool) -> None:
        self.schedule = schedule
        self.saved = saved
        self._update_status()

    def _clear(self):
        for w in self.winfo_children():
            w.destroy()

    # ------------------------------------------------------------------ screens
    def show_login(self):
        self._clear()
        self.user = None
        box = LoginWindow(self, self.auth, self.after_login)
        box.place(relx=0.5, rely=0.45, anchor="center")

    def after_login(self, person: Person):
        self.user = person
        self._clear()
        top = ttk.Frame(self, style="Top.TFrame", padding=(18, 10))
        top.pack(fill="x")
        ttk.Label(top, text="SLU Madrid · Course Scheduling", style="Top.TLabel").pack(side="left")
        ttk.Button(top, text="Log out", command=self.logout).pack(side="right")
        ttk.Label(top, text=person.display_name(), style="TopMuted.TLabel").pack(side="right", padx=15)
        self.status = ttk.Label(top, text="", style="TopMuted.TLabel")
        self.status.pack(side="right", padx=15)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        side = ttk.Frame(body, style="Sidebar.TFrame", padding=(0, 12), width=250)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ttk.Label(side, text="WORKFLOW", style="Muted.TLabel", background="white").pack(anchor="w", padx=14, pady=(0, 6))
        self.content = ttk.Frame(body, padding=18)
        self.content.pack(side="left", fill="both", expand=True)

        steps = DIRECTOR_STEPS if person.can_edit() else FACULTY_STEPS
        self.step_buttons = {}
        for label, view in steps:
            b = ttk.Button(side, text=label, style="Step.TButton", command=lambda v=view: self.show(v))
            b.pack(fill="x")
            self.step_buttons[view] = b
        tk.Label(side, text="SAINT LOUIS\nUNIVERSITY\nMADRID", font=("Georgia", 12, "bold"), fg="#003DA5",
                 bg="white", justify="left").pack(side="bottom", anchor="w", padx=14, pady=10)
        self._update_status()
        self.show(TimetableView if (self.schedule or not person.can_edit()) else ImportView)

    def show(self, view_class):
        for v, b in self.step_buttons.items():
            b.configure(style="StepOn.TButton" if v is view_class else "Step.TButton")
        for w in self.content.winfo_children():
            w.destroy()
        view_class(self.content, self).pack(fill="both", expand=True)

    def _update_status(self):
        if not hasattr(self, "status") or not self.status.winfo_exists():
            return
        if self.schedule is None:
            text = "No schedule yet"
        else:
            text = f"Schedule: {self.schedule.name}" + ("" if self.saved else " · unsaved changes")
        self.status.config(text=text)

    def logout(self):
        if self.user and self.user.can_edit() and not self.saved:
            if not messagebox.askyesno("Unsaved changes", "The schedule has unsaved changes. Log out anyway?"):
                return
        self.auth.logout()
        self.show_login()

    def quit_app(self):
        if self.user and self.user.can_edit() and not self.saved:
            if not messagebox.askyesno("Unsaved changes", "The schedule has unsaved changes. Quit anyway?"):
                return
        self.db.close()
        self.destroy()
