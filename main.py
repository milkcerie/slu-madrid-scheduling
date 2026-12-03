"""Start the SLU Madrid Course Scheduling application:  python main.py"""
import logging
import sys

from gui.main_window import MainWindow


def main() -> None:
    logging.basicConfig(filename="scheduler_errors.log", level=logging.ERROR,
                        format="%(asctime)s %(levelname)s %(message)s")
    db_path = sys.argv[1] if len(sys.argv) > 1 else "scheduler.db"   # e.g. a shared network folder
    MainWindow(db_path).mainloop()


if __name__ == "__main__":
    main()
