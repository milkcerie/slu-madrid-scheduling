"""Edit class & resolve conflicts (FR-16, FR-17, FR-18) - Mira's 'Edit and conflicts' Figma frame.

Left: the suggested options (best first) and a manual pick of days / period / room.
Right: a live checklist of every constraint for the chosen option.
'Apply' is disabled while any hard constraint fails; student clashes are only warnings.
"""
import tkinter as tk
from tkinter import ttk

from .style import BAD, CLASH, MUTED, OK

DAY_SETS = {"Mon/Wed": ["M", "W"], "Tue/Thu": ["T", "Th"], "Mon": ["M"], "Tue": ["T"], "Wed": ["W"], "Thu": ["Th"]}


class EditDialog(tk.Toplevel):
    def __init__(self, parent, app, section, on_done):
        super().__init__(parent)
        self.app, self.section, self.on_done = app, section, on_done
        self.m = app.manager
        self.schedule = app.schedule
        self.title(f"Edit {section.section_id()}")
        self.geometry("980x620")
        self.configure(bg="white")
        self.transient(parent.winfo_toplevel())

        c = section.course
        head = ttk.Frame(self, style="Card.TFrame", padding=14)
        head.pack(fill="x")
        ttk.Label(head, text=f"{section.section_id()} - {c.name}", style="Title.TLabel", background="white").pack(anchor="w")
        now = section.pattern.label() if section.pattern else "not scheduled"
        room = section.room.room_id if section.room else "no room"
        who = section.instructor.name if section.instructor else "no instructor"
        ttk.Label(head, background="white", style="Muted.TLabel",
                  text=f"{who} · {section.size()} students · now: {now}, {room}"
                       + (" · LOCKED" if section.locked else "")).pack(anchor="w")

        body = ttk.Frame(self, style="Card.TFrame", padding=(14, 0))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, style="Card.TFrame")
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(body, style="Card.TFrame", padding=(16, 0, 0, 0), width=420)
        right.pack(side="left", fill="y")
        right.pack_propagate(False)

        # suggested options
        ttk.Label(left, text="Suggested options (best first)", style="H2.TLabel", background="white").pack(anchor="w")
        self.tree = ttk.Treeview(left, columns=("time", "room", "result"), show="headings", height=9)
        for col, text, w in (("time", "Time", 230), ("room", "Room", 90), ("result", "Result", 200)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w, anchor="w")
        self.tree.pack(fill="x", pady=6)
        self.tree.bind("<<TreeviewSelect>>", self._pick_option)
        self.options = self.m.options(section, self.schedule)
        for i, o in enumerate(self.options[:25]):
            n = o.clashed_students()
            self.tree.insert("", "end", iid=str(i), values=(
                o.pattern.label(), o.room.room_id if o.room else "-",
                "OK" if n == 0 else f"{n} student clash(es)"))
        if not self.options:
            ttk.Label(left, text="No option satisfies every hard rule. Try a manual pick below.",
                      foreground=BAD, background="white").pack(anchor="w")

        # manual pick
        ttk.Label(left, text="Or choose manually", style="H2.TLabel", background="white").pack(anchor="w", pady=(10, 4))
        row = ttk.Frame(left, style="Card.TFrame")
        row.pack(anchor="w")
        periods = app.settings.periods
        self.days = ttk.Combobox(row, values=list(DAY_SETS), state="readonly", width=9)
        self.period = ttk.Combobox(row, values=[f"{p.pid} {p.start:%H:%M}" for p in periods], state="readonly", width=10)
        self.length = ttk.Combobox(row, values=["1 period", "2 periods"], state="readonly", width=9)
        self.room = ttk.Combobox(row, values=["(no room)"] + [f"{r.room_id} ({r.capacity})" for r in app.data.rooms],
                                 state="readonly", width=16)
        for w in (self.days, self.period, self.length, self.room):
            w.pack(side="left", padx=(0, 6))
            w.bind("<<ComboboxSelected>>", lambda e: self._manual())
        self._preset()

        # checklist
        ttk.Label(right, text="Constraint check", style="H2.TLabel", background="white").pack(anchor="w")
        self.chosen = ttk.Label(right, text="", background="white", style="Muted.TLabel", wraplength=390)
        self.chosen.pack(anchor="w", pady=(2, 6))
        self.checks = tk.Frame(right, bg="white")
        self.checks.pack(fill="x")
        self.result = tk.Label(right, text="", bg="white", wraplength=390, justify="left", anchor="w", padx=8, pady=6)
        self.result.pack(fill="x", pady=10)

        foot = ttk.Frame(self, style="Card.TFrame", padding=14)
        foot.pack(fill="x")
        self.apply_btn = ttk.Button(foot, text="Apply change", style="Primary.TButton", command=self.apply)
        self.apply_btn.pack(side="right")
        ttk.Button(foot, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        ttk.Button(foot, text="Unlock" if section.locked else "Lock here",
                   command=self.toggle_lock).pack(side="left")
        ttk.Button(foot, text="Unschedule", command=self.unschedule).pack(side="left", padx=6)

        self.pattern, self.room_obj = section.pattern, section.room
        if self.pattern is not None:
            self._evaluate()
        elif self.options:
            self.tree.selection_set("0")
        else:
            self._manual()

    # ------------------------------------------------------------------ choosing
    def _preset(self):
        s, periods = self.section, self.app.settings.periods
        if s.pattern is None:
            self.days.set("Mon/Wed"), self.period.set(self.period["values"][0]), self.length.set("1 period")
            self.room.set("(no room)")
            return
        slots = s.pattern.slots
        name = next((k for k, v in DAY_SETS.items() if v == [x.day for x in slots]), "Mon/Wed")
        self.days.set(name)
        first = next((i for i, p in enumerate(periods) if p.start == slots[0].start), 0)
        self.period.set(self.period["values"][first])
        self.length.set("2 periods" if len([p for p in periods if slots[0].start <= p.start < slots[0].end]) > 1
                        else "1 period")
        self.room.set(next((v for v in self.room["values"] if s.room and v.startswith(s.room.room_id + " ")),
                           "(no room)"))

    def _pick_option(self, _=None):
        sel = self.tree.selection()
        if not sel:
            return
        o = self.options[int(sel[0])]
        self.pattern, self.room_obj = o.pattern, o.room
        self._evaluate()

    def _manual(self):
        try:
            first = self.period.current()
            length = 2 if self.length.get().startswith("2") else 1
            if first < 0 or first + length > len(self.app.settings.periods):
                raise ValueError("That period is too late for a double class.")
            self.pattern = self.app.settings.pattern(DAY_SETS[self.days.get()], first, length)
        except (ValueError, KeyError) as e:
            self.chosen.config(text=str(e))
            self.apply_btn.state(["disabled"])
            return
        i = self.room.current()
        self.room_obj = self.app.data.rooms[i - 1] if i > 0 else None
        self.tree.selection_remove(self.tree.selection())
        self._evaluate()

    # ------------------------------------------------------------------ checking
    def _evaluate(self):
        violations = self.m.check(self.section, self.pattern, self.room_obj, self.schedule)
        self.chosen.config(text=f"{self.pattern.label()} · {self.room_obj.room_id if self.room_obj else 'no room'}")
        for w in self.checks.winfo_children():
            w.destroy()
        for c in self.m.constraints:
            mine = [v for v in violations if v.rule == c.name]
            ok = not mine
            colour = OK if ok else (BAD if c.hard else CLASH)
            mark = "✓" if ok else ("✗" if c.hard else "!")
            tk.Label(self.checks, text=f" {mark}  {c.name}" + ("" if c.hard else " (soft)"), bg=colour,
                     anchor="w").pack(fill="x", pady=1)
            for v in mine:
                tk.Label(self.checks, text="     " + v.message, bg="white", fg=MUTED, anchor="w",
                         wraplength=390, justify="left").pack(fill="x")
        hard = [v for v in violations if v.hard]
        soft = [v for v in violations if not v.hard]
        if hard:
            self.result.config(bg=BAD, text=f"{len(hard)} constraint(s) failed - fix them before applying.")
            self.apply_btn.state(["disabled"])
        else:
            self.result.config(bg=CLASH if soft else OK,
                               text=f"Allowed, with {sum(len(v.students) for v in soft)} student clash(es)." if soft
                               else "All constraints pass.")
            self.apply_btn.state(["!disabled"])

    # ------------------------------------------------------------------ actions
    def apply(self):
        self.schedule.move(self.section, self.pattern, self.room_obj)
        self.on_done()
        self.destroy()

    def toggle_lock(self):
        self.section.locked = not self.section.locked
        self.on_done()
        self.destroy()

    def unschedule(self):
        self.schedule.move(self.section, None, None)
        self.section.locked = False
        self.schedule.reasons[self.section.section_id()] = f"{self.section.section_id()}: removed by the Director."
        self.on_done()
        self.destroy()
