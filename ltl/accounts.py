"""Konta użytkowników i sesje logowania - wspólne dla Symulatora (Streamlit) i Kalkulatora (React/API).

* Hasła: scrypt z solą (biblioteka standardowa), porównanie w stałym czasie.
* Sesja: losowy token w ciasteczku ``ltl_session`` (w bazie tylko jego skrót SHA-256). Ciasteczka nie rozróżniają portów, więc
  logowanie w jednej aplikacji (port 8502) obowiązuje też w drugiej (port 8501) na tym samym serwerze.
* Każde konto ma swój format ustawień (``format_name``) - koszty i parametry zapisują się w nim automatycznie - oraz nazwę
  (``display_name``), która jest dyspozytorem zleceń i podpisem zmian.
* Samodzielne zakładanie kont (rejestracja), tryb ustawia administrator: ``code`` (domyślny, gdy ustawiono APP_PASSWORD: wystarczy kod firmy, konto działa od razu),
  ``approval`` (konto czeka, aż administrator je zatwierdzi; domyślny bez APP_PASSWORD) albo ``closed``. Konto z rejestracji ma rolę ``user``.
* Tryb: ``open`` (brak kont i brak APP_PASSWORD - jak dotąd), ``setup`` (brak kont, ale ustawiono APP_PASSWORD: pierwsze konto
  administratora zakłada się, podając to hasło serwera), ``login`` (są konta - logowanie obowiązkowe).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from .settings import DEFAULT_FORMAT
from .storage import InvalidName, NameExists, Store

COOKIE = "ltl_session"
SESSION_DAYS = 30
MIN_PASSWORD = 8
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{2,32}$")
LOCK_AFTER, LOCK_SECONDS = 5, 60
REGISTRATION_MODES = ("approval", "code", "closed")     # zatwierdzanie przez administratora / kod firmy / wyłączona
MAX_PENDING = 50                                          # tyle kont może czekać na zatwierdzenie (ochrona przed zaśmieceniem)


class AuthError(Exception):
    """Błąd logowania lub operacji na koncie; ``str(e)`` to komunikat dla użytkownika."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    h = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public(row) -> dict:
    return {"id": row[0], "username": row[1], "display_name": row[2], "format_name": row[3], "role": row[4],
            "active": bool(row[5]), "created_at": row[6], "last_login": row[7], "pending": bool(row[8])}


_COLS = "id, username, display_name, format_name, role, active, created_at, last_login, pending"


class Accounts:
    _failures: dict = {}                 # nazwa/adres -> (liczba porażek, blokada do) - wspólne dla procesu
    _lock = threading.Lock()

    def __init__(self, store: Store):
        self.store = store

    # ------------------------------------------------------------ tryb
    def user_count(self) -> int:
        with self.store._conn() as c:
            return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def mode(self) -> str:
        if self.user_count() > 0:
            return "login"
        return "setup" if os.environ.get("APP_PASSWORD") else "open"

    # ------------------------------------------------------------ blokada prób logowania
    @classmethod
    def _check_lock(cls, key: str) -> None:
        with cls._lock:
            fails, until = cls._failures.get(key, (0, 0.0))
            if until > time.monotonic():
                raise AuthError(f"Zbyt wiele nieudanych prób. Spróbuj ponownie za {int(until - time.monotonic()) + 1} s.")

    @classmethod
    def _fail(cls, key: str) -> None:
        with cls._lock:
            fails, until = cls._failures.get(key, (0, 0.0))
            fails = 0 if until and until <= time.monotonic() else fails
            fails += 1
            cls._failures[key] = (0, time.monotonic() + LOCK_SECONDS) if fails >= LOCK_AFTER else (fails, 0.0)

    @classmethod
    def _ok(cls, key: str) -> None:
        with cls._lock:
            cls._failures.pop(key, None)

    @classmethod
    def reset_locks(cls) -> None:
        with cls._lock:
            cls._failures.clear()

    # ------------------------------------------------------------ konta
    def _validate(self, username: str, display_name: str, password: str | None) -> tuple[str, str]:
        username, display_name = username.strip(), " ".join(display_name.split())
        if not USERNAME_RE.match(username):
            raise AuthError("Login: 2-32 znaki (litery, cyfry, kropka, myślnik, podkreślenie), bez spacji i polskich znaków.")
        if not display_name or len(display_name) > 60:
            raise AuthError("Podaj imię i nazwisko (do 60 znaków) - będzie widoczne jako dyspozytor zleceń.")
        if password is not None and len(password) < MIN_PASSWORD:
            raise AuthError(f"Hasło musi mieć co najmniej {MIN_PASSWORD} znaków.")
        return username, display_name

    def create_user(self, username: str, display_name: str, password: str, role: str = "user",
                    format_name: str | None = None) -> dict:
        username, display_name = self._validate(username, display_name, password)
        if role not in ("admin", "user"):
            raise AuthError("Rola: admin albo user.")
        fmt = (format_name or display_name).strip()
        try:                                                           # format ustawień konta: istniejący zostaje, nowy startuje od „Domyślnego”
            if self.store.get_format(fmt) is None:
                fmt = self.store.save_format(fmt, self.store.get_format(DEFAULT_FORMAT) or {})
        except InvalidName as e:
            raise AuthError(str(e))
        try:
            with self.store._conn() as c:
                uid = c.execute("INSERT INTO users (username, display_name, format_name, role, pw_hash, created_at) VALUES (?,?,?,?,?,?)",
                                (username, display_name, fmt, role, hash_password(password),
                                 datetime.now().isoformat(timespec="seconds"))).lastrowid
        except Exception as e:                                          # sqlite3.IntegrityError: login zajęty
            if "UNIQUE" in str(e):
                raise AuthError(f"Login „{username}” jest już zajęty.")
            raise
        return self.get_user(uid)

    def get_user(self, user_id: int) -> dict | None:
        with self.store._conn() as c:
            row = c.execute(f"SELECT {_COLS} FROM users WHERE id=?", (int(user_id),)).fetchone()
        return _public(row) if row else None

    def list_users(self) -> list[dict]:
        with self.store._conn() as c:
            return [_public(r) for r in c.execute(f"SELECT {_COLS} FROM users ORDER BY username COLLATE NOCASE")]

    def _admins_left(self, c, excluding: int) -> int:
        return c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (excluding,)).fetchone()[0]

    def update_user(self, user_id: int, display_name: str | None = None, role: str | None = None, active: bool | None = None,
                    format_name: str | None = None) -> dict:
        u = self.get_user(user_id)
        if u is None:
            raise AuthError("Nie ma takiego konta.")
        fmt = (format_name or "").strip()
        if fmt and self.store.get_format(fmt) is None:                 # format zakładamy poza transakcją (osobne połączenie z bazą)
            self.store.save_format(fmt, self.store.get_format(DEFAULT_FORMAT) or {})
        with self.store._conn() as c:
            if (role == "user" and u["role"] == "admin" or active is False and u["role"] == "admin") and self._admins_left(c, user_id) == 0:
                raise AuthError("Musi zostać co najmniej jeden aktywny administrator.")
            if display_name is not None:
                _, display_name = self._validate(u["username"], display_name, None)
                c.execute("UPDATE users SET display_name=? WHERE id=?", (display_name, user_id))
            if role is not None:
                if role not in ("admin", "user"):
                    raise AuthError("Rola: admin albo user.")
                c.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
            if active is not None:
                c.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))
                if active:
                    c.execute("UPDATE users SET pending=0 WHERE id=?", (user_id,))        # zatwierdzenie konta
                if not active:
                    c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            if fmt:
                c.execute("UPDATE users SET format_name=? WHERE id=?", (fmt, user_id))
        return self.get_user(user_id)

    def set_password(self, user_id: int, password: str, keep_session: str | None = None) -> None:
        if len(password) < MIN_PASSWORD:
            raise AuthError(f"Hasło musi mieć co najmniej {MIN_PASSWORD} znaków.")
        with self.store._conn() as c:
            c.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(password), user_id))
            if keep_session:
                c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user_id, _token_hash(keep_session)))
            else:
                c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    # ------------------------------------------------------------ logowanie i sesje
    def login(self, username: str, password: str, client: str = "") -> tuple[dict, str]:
        """(konto, token sesji) albo AuthError. Błędny login i błędne hasło dają ten sam komunikat."""
        key = f"u:{username.strip().casefold()}"
        keys = [key] + ([f"ip:{client}"] if client else [])
        for k in keys:
            self._check_lock(k)
        with self.store._conn() as c:
            row = c.execute(f"SELECT {_COLS}, pw_hash FROM users WHERE username=?", (username.strip(),)).fetchone()
        pw_ok = row is not None and check_password(password, row[9])
        if pw_ok and row[8]:                                             # hasło dobre, ale konto jeszcze niezatwierdzone
            raise AuthError("Konto czeka na zatwierdzenie przez administratora.")
        ok = pw_ok and bool(row[5])
        if not ok:
            if row is None:
                check_password(password, hash_password("x"))             # wyrównanie czasu odpowiedzi
            for k in keys:
                self._fail(k)
            raise AuthError("Nieprawidłowy login lub hasło.")
        for k in keys:
            self._ok(k)
        user = _public(row[:9])
        token = secrets.token_urlsafe(32)
        now = datetime.now()
        with self.store._conn() as c:
            c.execute("DELETE FROM sessions WHERE expires_at<?", (now.isoformat(timespec="seconds"),))
            c.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                      (_token_hash(token), user["id"], now.isoformat(timespec="seconds"),
                       (now + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")))
            c.execute("UPDATE users SET last_login=? WHERE id=?", (now.isoformat(timespec="seconds"), user["id"]))
        return user, token

    def user_for_token(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self.store._conn() as c:
            row = c.execute("SELECT u.id, u.username, u.display_name, u.format_name, u.role, u.active, u.created_at, u.last_login, "
                            "u.pending, s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",
                            (_token_hash(token),)).fetchone()
        if row is None or not row[5] or row[9] < datetime.now().isoformat(timespec="seconds"):
            return None
        return _public(row[:9])

    def logout(self, token: str | None) -> None:
        if token:
            with self.store._conn() as c:
                c.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))

    # ------------------------------------------------------------ rejestracja (samodzielne zakładanie kont)
    def registration_mode(self) -> str:
        with self.store._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key='registration'").fetchone()
        if row and row[0] in REGISTRATION_MODES:
            return row[0]
        return "code" if os.environ.get("APP_PASSWORD") else "approval"      # domyślnie kod firmy (gdy serwer ma APP_PASSWORD)

    def set_registration_mode(self, mode: str) -> None:
        if mode not in REGISTRATION_MODES:
            raise AuthError("Tryb rejestracji: approval, code albo closed.")
        with self.store._conn() as c:
            c.execute("INSERT INTO meta (key, value) VALUES ('registration', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (mode,))

    def pending_count(self) -> int:
        with self.store._conn() as c:
            return c.execute("SELECT COUNT(*) FROM users WHERE pending=1").fetchone()[0]

    def register(self, username: str, display_name: str, password: str, code: str = "", client: str = "") -> dict:
        """Samodzielne założenie konta (rola user). Zwraca konto; ``pending`` = czeka na zatwierdzenie przez administratora."""
        if self.user_count() == 0:
            raise AuthError("Najpierw trzeba utworzyć konto administratora.")
        mode = self.registration_mode()
        if mode == "closed":
            raise AuthError("Zakładanie kont jest wyłączone. Poproś administratora o konto.")
        key = f"reg:{client}" if client else "reg:?"
        self._check_lock(key)
        if mode == "code":
            expected = os.environ.get("APP_PASSWORD", "")
            if not expected:
                raise AuthError("Kod firmy nie jest ustawiony na serwerze. Poproś administratora o konto.")
            if not hmac.compare_digest(code.encode(), expected.encode()):
                self._fail(key)
                raise AuthError("Nieprawidłowy kod firmy.")
        elif self.pending_count() >= MAX_PENDING:
            raise AuthError("Zbyt wiele kont czeka na zatwierdzenie. Poproś administratora o konto.")
        user = self.create_user(username, display_name, password, role="user")
        if mode == "approval":
            with self.store._conn() as c:
                c.execute("UPDATE users SET pending=1, active=0 WHERE id=?", (user["id"],))
            user = self.get_user(user["id"])
        self._ok(key)
        return user

    def delete_pending(self, user_id: int) -> None:
        """Odrzucenie oczekującego konta (usuwa je). Zatwierdzonych kont nie usuwamy - wyłącza się je."""
        with self.store._conn() as c:
            n = c.execute("DELETE FROM users WHERE id=? AND pending=1", (int(user_id),)).rowcount
        if not n:
            raise AuthError("Można odrzucić tylko konto oczekujące na zatwierdzenie.")

    # ------------------------------------------------------------ pierwsze konto
    def setup_first_admin(self, setup_password: str, username: str, display_name: str, password: str) -> dict:
        if self.user_count() > 0:
            raise AuthError("Konta już istnieją - zaloguj się.")
        expected = os.environ.get("APP_PASSWORD", "")
        if expected and not hmac.compare_digest(setup_password.encode(), expected.encode()):
            raise AuthError("Nieprawidłowe hasło serwera (APP_PASSWORD z pliku .env).")
        return self.create_user(username, display_name, password, role="admin")


def owner_of(user: dict | None, header_name: str = "") -> tuple[str, str]:
    """(nazwa do podpisów i dyspozytora, klucz właściciela planów osobistych). Zalogowany: nazwa konta i login;
    bez kont (tryb open): imię z nagłówka/pola, klucz = imię małymi literami."""
    if user:
        return user["display_name"], user["username"].casefold()
    name = " ".join(header_name.split())
    return name, name.casefold()
