"""Log in | Register window (first step of the sequence diagram and use case diagram)."""
import tkinter as tk
from tkinter import ttk

from slu_scheduler.auth_service import AuthError, AuthService
from slu_scheduler.models import Role

from .style import NAVY


class LoginWindow(ttk.Frame):
    def __init__(self, master, auth: AuthService, on_login):
        super().__init__(master, padding=30, style="Card.TFrame")
        self.auth = auth
        self.on_login = on_login

        ttk.Label(self, text="SLU Madrid Course Scheduling", style="Title.TLabel", background="white").pack(anchor="w")
        ttk.Label(self, text="Log in | Register", style="Muted.TLabel", background="white").pack(anchor="w", pady=(0, 15))
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True)
        tabs.add(self._login_tab(tabs), text="Log in · Returning user")
        tabs.add(self._register_tab(tabs), text="Register · First time user")
        if auth.needs_first_director():
            tabs.select(1)
        self.message = tk.Label(self, text="", fg="#B42318", bg="white", wraplength=380, justify="left")
        self.message.pack(anchor="w", pady=(10, 0))

    def _field(self, parent, label, show=None):
        ttk.Label(parent, text=label).pack(anchor="w", pady=(8, 2))
        e = ttk.Entry(parent, width=40, show=show or "")
        e.pack(anchor="w")
        return e

    def _login_tab(self, parent):
        f = ttk.Frame(parent, padding=15)
        self.l_email = self._field(f, "E-mail")
        self.l_pw = self._field(f, "Password", show="•")
        self.l_pw.bind("<Return>", lambda e: self._login())
        ttk.Button(f, text="Log in", style="Primary.TButton", command=self._login).pack(anchor="w", pady=15)
        return f

    def _register_tab(self, parent):
        f = ttk.Frame(parent, padding=15)
        first = self.auth.needs_first_director()
        ttk.Label(f, wraplength=380, style="Muted.TLabel",
                  text=("No accounts yet: create the Director account." if first else
                        "Only the Director can register new accounts. Log in as Director and use Users.")).pack(anchor="w")
        self.r_name = self._field(f, "Full name")
        self.r_email = self._field(f, "E-mail")
        self.r_pw = self._field(f, "Password (at least 8 characters)", show="•")
        b = ttk.Button(f, text="Register Director account", style="Primary.TButton", command=self._register)
        b.pack(anchor="w", pady=15)
        if not first:
            for w in (self.r_name, self.r_email, self.r_pw, b):
                w.state(["disabled"])
        return f

    def _login(self):
        try:
            person = self.auth.login(self.l_email.get(), self.l_pw.get())
        except AuthError as e:
            self.message.config(text=str(e))
            return
        self.on_login(person)

    def _register(self):
        try:
            self.auth.register(self.r_name.get(), self.r_email.get(), self.r_pw.get(), Role.DIRECTOR)
            person = self.auth.login(self.r_email.get(), self.r_pw.get())
        except AuthError as e:
            self.message.config(text=str(e))
            return
        self.on_login(person)
