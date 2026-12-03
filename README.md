# SLU Madrid – Faculty Course Scheduling

Desktop app (Python 3.11+, Tkinter, SQLite) that reads the director's Excel files, builds a
conflict-free weekly timetable, lets the Director review/edit/lock it, saves versions and exports to Excel.

## Run it

```bash
pip install -r requirements.txt        # openpyxl (+ pytest for the tests)
python main.py                         # creates scheduler.db next to it on first run
```

Linux only: Tkinter may need `sudo apt install python3-tk`. Windows/macOS Python already includes it.

1. **Register** – the first account is the Director. After that only the Director adds accounts (Users screen).
2. **Import data** – *Choose Excel files…* or *Load sample data* (`sample_data/`). Problems are listed as Error / Warning / Info.
3. **Rooms, time slots & rules** – periods (08:00–20:30 only), classrooms, M1/M2 split limit and policy.
4. **Generate schedule** – stored automatically as a version in the database.
5. **Review and edit** – click a class: suggested options, manual pick, live constraint checklist, Lock / Unschedule.
   *Regenerate (keep locked)* re-plans everything except locked classes.
6. **Export to Excel** – full workbook (master, weekly grid, one sheet per instructor and room, M1/M2 groups, conflicts) or one timetable.

### Three user types

| Role | Can do |
|---|---|
| **Director** | everything: import, rules, generate, edit/lock, save versions, export, manage users |
| **Faculty** | read-only: sees *Timetable* and *Export*, starts on their own timetable, may look at any timetable |
| **Student** | read-only: sees only their own timetable and can export only that (account name must match the enrollment sheet) |

The GUI never checks the type of the user; it asks the object (`can_edit()`, `can_view_all()`,
`visible_sections()`, `start_filter()` are overridden in `Director`, `Faculty`, `Student`).

### Several users at the same time

Put `scheduler.db` in a shared folder and start each copy with `python main.py <path-to-shared>/scheduler.db`.
SQLite runs in WAL mode with a 10 s busy timeout, so people can read while someone saves. Saves never overwrite:
each save is a new version, and if someone else saved since you opened the schedule you get a warning first.
*Saved versions → Refresh* shows other people's saves.

### Errors

Every unexpected error is caught (`MainWindow.report_callback_exception`), shown as a message and written to
`scheduler_errors.log`. Expected problems (bad Excel file, wrong password, file open in Excel, database busy)
get their own friendly message.

## Tests

```bash
python -m pytest --cov=slu_scheduler tests     # 44 tests, ~96 % coverage
```

## Input files

| Sheet (detected by its content) | What is read |
|---|---|
| Final Enrollment | one row per student, `Course 1..5` columns; the course list + credits on the right |
| Teacher Availability | `code`, `: TITLE`, instructor, option 1, option 2 (free text, e.g. "M/W 1st or second period") |
| Class Periods | the period times (e.g. 9:30-10:50) |
| Classrooms | `Room`, `Capacity` (the sample file is invented – the school has not sent the real one) |

## Scheduling rules

* Classes meet **Mon/Wed or Tue/Thu** in the same period. 5-credit Spanish takes **two periods in a row** (toggle).
* "two classes in a row" in the availability = one double meeting per week.
* Options on two different days with exact times (Art at the Prado: Tue class + Thu museum) become a fixed pattern.
* Blank availability = any time (reported as a warning so the director can confirm).
* Hard rules (never broken): instructor available, instructor not double-booked, has a room, room big enough,
  room free, inside campus hours. Soft rule: students free – avoided, and any clash is reported.
* Courses above the split limit (30) become M1 + M2 (alphabetical, balanced or conflict-aware).
* Algorithm: greedy, **most constrained section first** (fewest possible times, then biggest), smallest room that
  fits, lowest cost (mostly student clashes); then up to 3 repair passes. Anything that cannot be placed is listed
  with the reason.

## Code map (matches the Lucid diagrams)

| Lucid | File |
|---|---|
| Person (abstract), Director, Faculty, Student, Role | `slu_scheduler/models/person.py` |
| Course, Section, Student | `slu_scheduler/models/course.py` |
| TimeSlot, MeetingPattern | `slu_scheduler/models/timeslot.py` |
| Classroom | `slu_scheduler/models/classroom.py` |
| Schedule | `slu_scheduler/models/schedule.py` |
| Constraint (abstract) + 7 rules | `slu_scheduler/constraints.py` |
| Scheduling Engine (SchedulingManager) | `slu_scheduler/scheduling_manager.py` |
| Excel import + validation | `slu_scheduler/importer.py`, `dataset.py` |
| Database (SQLite) | `slu_scheduler/database.py` |
| AuthService (PBKDF2, lockout) | `slu_scheduler/auth_service.py` |
| Excel export | `slu_scheduler/exporter.py` |
| Time slots / rules | `slu_scheduler/settings.py` |
| App (GUI) MainWindow + screens | `gui/` (`main_window.py`, `login_window.py`, `views.py`, `timetable_view.py`, `edit_dialog.py`) |

`slu_scheduler/` never imports Tkinter, so all logic is testable without the GUI.

Other folders: `data-cleaning/` (stand-alone cleaning script + rules), `react-prototype/` (the earlier web mock-up of Mira's Figma).
