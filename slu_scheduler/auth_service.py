"""AuthService: register and log in (FR-21, FR-22, NFR-11).

Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes (100,000 iterations,
16-byte random salt) and compared in constant time. After 5 wrong passwords the
account is locked for 15 minutes.
"""
import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta

from .database import Database
from .models import Director, Faculty, Person, Role, Student

ITERATIONS = 100_000
MAX_ATTEMPTS = 5
LOCK_TIME = timedelta(minutes=15)


class AuthError(Exception):
    pass


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)


class AuthService:
    def __init__(self, db: Database):
        self.db = db
        self.current: Person | None = None

    def needs_first_director(self) -> bool:
        return self.db.count_users() == 0

    def register(self, name: str, email: str, password: str, role: Role) -> Person:
        """First account ever must be a Director. After that only a logged-in Director may register people."""
        if self.needs_first_director():
            if role != Role.DIRECTOR:
                raise AuthError("The first account must be a Director.")
        elif self.current is None or not isinstance(self.current, Director):
            raise AuthError("Only a logged-in Director can register new accounts.")
        name, email = name.strip(), email.strip().lower()
        if not name:
            raise AuthError("Please enter a name.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise AuthError("Please enter a valid e-mail address.")
        if len(password) < 8:
            raise AuthError("The password must be at least 8 characters.")
        if self.db.get_user(email) is not None:
            raise AuthError("An account with this e-mail already exists.")
        person = {Role.DIRECTOR: Director, Role.FACULTY: Faculty, Role.STUDENT: Student}[role](name, email)
        person.salt = os.urandom(16)
        person.password_hash = hash_password(password, person.salt)
        self.db.save_user(person)
        return person

    def login(self, email: str, password: str, now: datetime | None = None) -> Person:
        now = now or datetime.now()
        person = self.db.get_user(email)
        if person is None:
            raise AuthError("Wrong e-mail or password.")
        if person.is_locked(now):
            mins = max(1, int((person.locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(f"Too many wrong passwords. Try again in {mins} minute(s).")
        if not hmac.compare_digest(hash_password(password, person.salt), person.password_hash):
            person.failed_attempts += 1
            if person.failed_attempts >= MAX_ATTEMPTS:
                person.locked_until = now + LOCK_TIME
                person.failed_attempts = 0
                self.db.save_user(person)
                raise AuthError("Too many wrong passwords. The account is locked for 15 minutes.")
            self.db.save_user(person)
            left = MAX_ATTEMPTS - person.failed_attempts
            raise AuthError(f"Wrong e-mail or password. {left} attempt(s) left.")
        person.failed_attempts = 0
        person.locked_until = None
        self.db.save_user(person)
        self.current = person
        return person

    def logout(self) -> None:
        self.current = None
