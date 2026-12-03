"""Colours and ttk styles (SLU blue, like Mira's Figma mockup)."""
from tkinter import ttk

NAVY = "#003DA5" #royal blue - main ui color
DARK = "#002B73"
BG = "#F4F6FA" #white
OK = "#DDEBFF"
CLASH = "#FFF1C2"
BAD = "#FFD9D6"
LOCKED = "#E4E7EC"
TEXT = "#1D2939"
MUTED = "#667085"
SEVERITY_COLOURS = {"Error": "#FFD9D6", "Warning": "#FFF1C2", "Info": "#EEF2F6"}


def apply_style(root) -> None:
    root.configure(bg=BG)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", font=("Helvetica", 11), background=BG, foreground=TEXT)
    s.configure("Card.TFrame", background="white")
    s.configure("Sidebar.TFrame", background="white")
    s.configure("Top.TFrame", background=NAVY)
    s.configure("Top.TLabel", background=NAVY, foreground="white", font=("Helvetica", 13, "bold"))
    s.configure("TopMuted.TLabel", background=NAVY, foreground="#C7D7FE")
    s.configure("Title.TLabel", font=("Helvetica", 17, "bold"))
    s.configure("H2.TLabel", font=("Helvetica", 13, "bold"))
    s.configure("Muted.TLabel", foreground=MUTED)
    s.configure("Step.TButton", anchor="w", padding=(14, 9), background="white", borderwidth=0)
    s.map("Step.TButton", background=[("active", "#EEF4FF"), ("pressed", "#DDEBFF")])
    s.configure("StepOn.TButton", anchor="w", padding=(14, 9), background="#DDEBFF", borderwidth=0,
                font=("Helvetica", 11, "bold"))
    s.configure("Primary.TButton", background=NAVY, foreground="white", padding=(14, 7))
    s.map("Primary.TButton", background=[("active", DARK), ("disabled", "#98A2B3")])
    s.configure("Treeview", rowheight=24)
    s.configure("Treeview.Heading", font=("Helvetica", 11, "bold"))
    s.configure("Chip.TLabel", background="white", padding=(10, 5), font=("Helvetica", 11, "bold"))
