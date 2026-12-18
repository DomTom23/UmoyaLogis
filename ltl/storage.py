"""Baza danych (SQLite): zapisane tabele zleceń i rankingi pod nazwą nadaną przez użytkownika.

Plik bazy: zmienna środowiskowa ``LTL_DB_PATH`` albo ``data/umoyalogis.db`` w katalogu projektu.
Każda operacja otwiera własne krótkie połączenie (bezpieczne przy wielu sesjach Streamlita).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from .cargo import MAX_LDM, MAX_T
from .parsers import COLUMNS, FX_COLUMNS, TEXT_COLUMNS, UID_COLUMN, WINDOW_COLUMNS

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "umoyalogis.db"
KINDS = ("orders", "ranking")
DATE_COLS = ("load_date", "unload_date")
NUM_COLS = ("weight_t", "ldm", "distance_km", "price_eur")
MAX_NAME = 80
DB_COLS = ["order_no"] + COLUMNS[1:]        # kolumna "id" tabeli zleceń to w bazie order_no
OUTCOMES = ["", "zrealizowane", "przegrane", "nieaktualne"]


class NameExists(Exception):
    """Tabela o tej nazwie już istnieje (zapis bez nadpisywania)."""


class InvalidName(ValueError):
    pass


class PlanConflict(Exception):
    """Plan zmienił ktoś inny w międzyczasie (wersja w bazie jest nowsza niż ta, którą edytowano)."""

    def __init__(self, current: dict | None):
        super().__init__("plan został zmieniony przez inną osobę")
        self.current = current


class Locked(Exception):
    """Zmiana niedozwolona w obecnym stanie trasy: zakończona trasa jest zamrożona (zmienia się tylko płatności), a w trasie w trakcie
    edytuje się wyłącznie wybrany wariant."""


class StatusConflict(Exception):
    """Trasa ma już inny status, niż zakładał wywołujący (ktoś zmienił go w międzyczasie) albo jej nie ma (``current`` = None)."""

    def __init__(self, current: str | None):
        super().__init__("status trasy został zmieniony")
        self.current = current


STATUSES = ("draft", "active", "done")              # trasa robocza / w trakcie / zakończona
STATUS_NAMES = {"draft": "robocza", "active": "w trakcie", "done": "zakończona"}
# Kolejność jazdy auta: najpierw trasy zakończone, potem w trakcie, na końcu robocze (w grupie wg ``seq``). Tak liczy się start kolejnej trasy
# (koniec poprzedniej), niezależnie od tego, jak lista jest pokazana na ekranie.
CHAIN_ORDER = "CASE status WHEN 'done' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, seq, id"


def db_path() -> Path:
    return Path(os.environ.get("LTL_DB_PATH") or DEFAULT_DB)


def clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise InvalidName("Podaj nazwę tabeli.")
    if len(name) > MAX_NAME:
        raise InvalidName(f"Nazwa jest za długa (maks. {MAX_NAME} znaków).")
    return name


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode = WAL")       # kilku użytkowników naraz: odczyty nie blokują zapisu
            c.executescript("""
                CREATE TABLE IF NOT EXISTS saved_tables (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL CHECK (kind IN ('orders', 'ranking')),
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    n_rows INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    UNIQUE (kind, name)
                );
                CREATE TABLE IF NOT EXISTS saved_orders (
                    table_id INTEGER NOT NULL REFERENCES saved_tables(id) ON DELETE CASCADE,
                    row_no INTEGER NOT NULL,
                    order_no TEXT, source TEXT,
                    start_country TEXT, start_postal TEXT, start_city TEXT,
                    end_country TEXT, end_postal TEXT, end_city TEXT,
                    load_date TEXT, unload_date TEXT,
                    load_from TEXT, load_to TEXT, unload_from TEXT, unload_to TEXT,
                    weight_t REAL, ldm REAL, distance_km REAL, price_eur REAL,
                    client TEXT, load_type TEXT, vehicles TEXT, body TEXT, extras TEXT, description TEXT,
                    status TEXT, defaults_used TEXT,
                    PRIMARY KEY (table_id, row_no)
                );
                CREATE TABLE IF NOT EXISTS saved_rankings (
                    table_id INTEGER PRIMARY KEY REFERENCES saved_tables(id) ON DELETE CASCADE,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS offer_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT NOT NULL UNIQUE,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    seen_count INTEGER NOT NULL DEFAULT 1,
                    source TEXT,
                    start_country TEXT, start_postal TEXT, start_city TEXT,
                    end_country TEXT, end_postal TEXT, end_city TEXT,
                    load_date TEXT, unload_date TEXT,
                    weight_t REAL, ldm REAL, distance_km REAL, price_eur REAL,
                    client TEXT NOT NULL DEFAULT '',
                    load_type TEXT, vehicles TEXT, body TEXT, extras TEXT, description TEXT,
                    realized_price_eur REAL,
                    outcome TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT ''
                );
                -- dziennik zmian zlecen (jedna baza zlecen): kto, kiedy i skad poprawil jaka wartosc; uid = odcisk pierwotnej oferty (offer_history.fingerprint)
                CREATE TABLE IF NOT EXISTS order_changes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    by TEXT NOT NULL DEFAULT '',
                    origin TEXT NOT NULL DEFAULT '',
                    field TEXT NOT NULL,
                    old TEXT,
                    new TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_order_changes_uid ON order_changes(uid);
                CREATE INDEX IF NOT EXISTS idx_history_client ON offer_history(client);
                CREATE INDEX IF NOT EXISTS idx_history_seen ON offer_history(first_seen_at);
                -- kierowcy do wyboru z listy rozwijanej na trasie (``routes.driver`` trzyma nazwę, więc usunięcie z listy nie kasuje historii)
                CREATE TABLE IF NOT EXISTS drivers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vehicles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    note TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    max_ldm REAL NOT NULL DEFAULT 15.6,
                    max_weight_t REAL NOT NULL DEFAULT 26,
                    start_country TEXT NOT NULL DEFAULT '',
                    start_postal TEXT NOT NULL DEFAULT '',
                    start_city TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS routes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL CHECK (scope IN ('personal', 'group')),
                    owner TEXT NOT NULL DEFAULT '',
                    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                    code TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    active_variant_id INTEGER,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    started_at TEXT,
                    finished_at TEXT,
                    finished_by TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS variants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    route_id INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL DEFAULT 1,
                    label TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    updated_by TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    format_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
                    pw_hash TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_login TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS table_views (
                    owner TEXT NOT NULL,
                    name TEXT NOT NULL,
                    data TEXT NOT NULL,
                    is_default INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (owner, name)
                );
                CREATE TABLE IF NOT EXISTS pool_orders (
                    owner TEXT PRIMARY KEY,
                    saved_at TEXT NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings_formats (
                    name TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL CHECK (scope IN ('personal', 'group')),
                    owner TEXT NOT NULL DEFAULT '',
                    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                    data TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    updated_by TEXT NOT NULL DEFAULT '',
                    UNIQUE (scope, owner, vehicle_id)
                );
                -- Archiwum zakończonych tras (do analiz): płaskie tabele trasy i jej zleceń, zapisywane w chwili zakończenia trasy.
                -- ``sheet`` i ``plan`` to zamrożona migawka (arkusz trasy i plan wariantu) - lista „Zakończone” czyta ją zamiast liczyć trasę od nowa.
                CREATE TABLE IF NOT EXISTS archive_routes (
                    route_id INTEGER PRIMARY KEY,
                    code TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'group',
                    owner TEXT NOT NULL DEFAULT '',
                    vehicle_id INTEGER NOT NULL,
                    vehicle TEXT NOT NULL DEFAULT '',
                    variant_id INTEGER,
                    variant_label TEXT NOT NULL DEFAULT '',
                    n_variants INTEGER NOT NULL DEFAULT 1,
                    format_name TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    finished_at TEXT NOT NULL,
                    finished_by TEXT NOT NULL DEFAULT '',
                    start_date TEXT, end_date TEXT, from_place TEXT, to_place TEXT,
                    n_orders INTEGER NOT NULL DEFAULT 0,
                    n_cancelled INTEGER NOT NULL DEFAULT 0,
                    days INTEGER, km REAL, loaded_km REAL, empty_km REAL, drive_h REAL,
                    freight_eur REAL, extra_eur REAL, revenue_eur REAL,
                    cost_eur REAL, fuel_eur REAL, tolls_eur REAL, labor_eur REAL, fees_eur REAL, idle_eur REAL,
                    profit_eur REAL, margin_pct REAL, profit_per_km REAL, profit_per_day REAL,
                    peak_ldm REAL, peak_weight_t REAL, max_ldm REAL, max_weight_t REAL,
                    evaluated INTEGER NOT NULL DEFAULT 0,
                    routing_ok INTEGER NOT NULL DEFAULT 1,
                    in_windows INTEGER,
                    late_h REAL,
                    assumptions TEXT,
                    sheet TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    archived_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_archive_routes_vehicle ON archive_routes(vehicle_id, finished_at);
                CREATE TABLE IF NOT EXISTS archive_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    route_id INTEGER NOT NULL REFERENCES archive_routes(route_id) ON DELETE CASCADE,
                    pos INTEGER NOT NULL,
                    order_code TEXT, order_id TEXT, client TEXT, dispatcher TEXT,
                    from_country TEXT, from_postal TEXT, from_city TEXT, to_country TEXT, to_postal TEXT, to_city TEXT,
                    load_date TEXT, unload_date TEXT,
                    ldm REAL, weight_t REAL, km REAL,
                    price_eur REAL, extra_eur REAL, total_eur REAL,
                    cancelled INTEGER NOT NULL DEFAULT 0, estimated INTEGER NOT NULL DEFAULT 0,
                    cost_eur REAL, fuel_eur REAL, tolls_eur REAL, fees_eur REAL, margin_eur REAL, margin_per_km REAL, rate_per_km REAL,
                    pay_status TEXT, pay_term_days INTEGER, pay_due TEXT, note TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_archive_orders_route ON archive_orders(route_id);
                -- kilometry, myto i paliwo trasy w poszczególnych krajach (jedna trasa = kilka wierszy) - do analiz kosztów wg kraju
                CREATE TABLE IF NOT EXISTS archive_countries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    route_id INTEGER NOT NULL REFERENCES archive_routes(route_id) ON DELETE CASCADE,
                    cc TEXT NOT NULL, km REAL, tolls_eur REAL, fuel_eur REAL
                );
                CREATE INDEX IF NOT EXISTS idx_archive_countries_route ON archive_countries(route_id);
            """)
            # migracja baz utworzonych we wcześniejszych wersjach (nowe kolumny dopisujemy na końcu)
            for table, new_cols in (("saved_orders", ("client", "load_type", "vehicles", "body", "extras", "description",
                                       *WINDOW_COLUMNS)),
                                    ("offer_history", ("load_type", "vehicles", "body", "extras", "description", *WINDOW_COLUMNS))):
                have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                for col in new_cols:
                    if col not in have:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")

            have = {r[1] for r in c.execute("PRAGMA table_info(saved_orders)")}             # kwota i waluta z oferty (przeliczanie po zmianie kursu)
            for col, typ in zip(FX_COLUMNS, ("REAL", "TEXT", "REAL")):
                if col not in have:
                    c.execute(f"ALTER TABLE saved_orders ADD COLUMN {col} {typ}")

            if "uid" not in have:                                                            # stały identyfikator zlecenia (jedna baza zleceń)
                c.execute("ALTER TABLE saved_orders ADD COLUMN uid TEXT")
            have_h = {r[1] for r in c.execute("PRAGMA table_info(offer_history)")}
            for col in ("edited_at", "edited_by"):                                           # kiedy i kto poprawił zlecenie w historii
                if col not in have_h:
                    c.execute(f"ALTER TABLE offer_history ADD COLUMN {col} TEXT")

            if "pending" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:      # konta czekające na zatwierdzenie
                c.execute("ALTER TABLE users ADD COLUMN pending INTEGER NOT NULL DEFAULT 0")

            have = {r[1] for r in c.execute("PRAGMA table_info(routes)")}                      # status trasy: robocza / w trakcie / zakończona
            for col, ddl in (("status", "TEXT NOT NULL DEFAULT 'draft'"), ("started_at", "TEXT"), ("finished_at", "TEXT"),
                             ("finished_by", "TEXT NOT NULL DEFAULT ''"), ("driver", "TEXT NOT NULL DEFAULT ''")):
                if col not in have:
                    try:
                        c.execute(f"ALTER TABLE routes ADD COLUMN {col} {ddl}")
                    except sqlite3.OperationalError as e:                    # drugi proces (Streamlit i API startują razem) zdążył pierwszy
                        if "duplicate column" not in str(e).lower():
                            raise

            if "driver" not in {r[1] for r in c.execute("PRAGMA table_info(archive_routes)")}:       # kierowca trasy zapisany w archiwum
                try:
                    c.execute("ALTER TABLE archive_routes ADD COLUMN driver TEXT NOT NULL DEFAULT ''")
                except sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e).lower():
                        raise

        self._migrate_plans_to_routes()
        self._migrate_vehicle_limits()

    def _migrate_vehicle_limits(self) -> None:
        """Jednorazowo: pojazdy z dawnymi limitami domyślnymi (13,6 LDM / 24 t) dostają nowe (15,6 LDM / 26 t, patrz ``cargo``) - Kalkulator ma
        liczyć przeładowanie tak samo jak Symulator. Pojazdy z własnymi wartościami zostają bez zmian; późniejsze ręczne zmiany też (migracja nie wraca)."""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM meta WHERE key='vehicle_limits_v2'").fetchone():
                return
            c.execute("UPDATE vehicles SET max_ldm=?, max_weight_t=? WHERE ABS(max_ldm-13.6)<1e-9 AND ABS(max_weight_t-24)<1e-9", (MAX_LDM, MAX_T))
            c.execute("INSERT INTO meta (key, value) VALUES ('vehicle_limits_v2', ?)", (datetime.now().isoformat(timespec="seconds"),))

    def _migrate_plans_to_routes(self) -> None:
        """Jednorazowo: dotychczasowe plany pojazdów (po jednym na pojazd i tryb pracy) stają się trasą z jednym wariantem."""
        with self._conn() as c:
            if c.execute("SELECT 1 FROM meta WHERE key='plans_migrated'").fetchone():
                return
            now = datetime.now().isoformat(timespec="seconds")
            for scope, owner, vid, data, version, upd, by in c.execute(
                    "SELECT scope, owner, vehicle_id, data, version, updated_at, updated_by FROM plans ORDER BY id").fetchall():
                code = self._next_route_code(c, upd[:7])
                seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM routes WHERE scope=? AND owner=? AND vehicle_id=?",
                                (scope, owner, vid)).fetchone()[0]
                rid = c.execute("INSERT INTO routes (scope, owner, vehicle_id, code, seq, created_at, updated_at) "
                                "VALUES (?,?,?,?,?,?,?)", (scope, owner, vid, code, seq, upd, upd)).lastrowid
                vrid = c.execute("INSERT INTO variants (route_id, seq, label, data, version, updated_at, updated_by) "
                                 "VALUES (?,?,?,?,?,?,?)", (rid, 1, "Wariant 1", data, version, upd, by)).lastrowid
                c.execute("UPDATE routes SET active_variant_id=? WHERE id=?", (vrid, rid))
            c.execute("INSERT INTO meta (key, value) VALUES ('plans_migrated', ?)", (now,))

    @staticmethod
    def _next_route_code(c, month: str | None = None) -> str:
        """Numer trasy TR-RRRR/MM-NNNN: kolejny numer w danym miesiącu, wspólny dla wszystkich pojazdów."""
        month = (month or datetime.now().strftime("%Y-%m"))[:7]
        prefix = f"TR-{month.replace('-', '/')}-"
        last = c.execute("SELECT MAX(code) FROM routes WHERE code LIKE ?", (prefix + "%",)).fetchone()[0]
        n = int(last.rsplit("-", 1)[1]) + 1 if last else 1
        return f"{prefix}{n:04d}"

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def version_token(self) -> tuple:
        """Tani znacznik „czy baza się zmieniła” (czas i rozmiar pliku bazy oraz dziennika WAL) - do buforowania
        odczytów, które inaczej wykonywałyby się przy każdym przeładowaniu strony."""
        out = []
        for suffix in ("", "-wal"):
            try:
                st_ = os.stat(f"{self.path}{suffix}")
                out.append((st_.st_mtime_ns, st_.st_size))
            except OSError:
                out.append((0, 0))
        return tuple(out)

    # ------------------------------------------------------------ zapis
    def _upsert_header(self, c, kind: str, name: str, n_rows: int, note: str, overwrite: bool) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        row = c.execute("SELECT id, created_at FROM saved_tables WHERE kind=? AND name=?", (kind, name)).fetchone()
        if row and not overwrite:
            raise NameExists(name)
        if row:
            c.execute("DELETE FROM saved_tables WHERE id=?", (row[0],))   # kaskadowo usuwa stare wiersze
        cur = c.execute(
            "INSERT INTO saved_tables (kind, name, created_at, updated_at, n_rows, note) VALUES (?,?,?,?,?,?)",
            (kind, name, row[1] if row else now, now, n_rows, note))
        return cur.lastrowid

    def save_orders(self, name: str, df: pd.DataFrame, note: str = "", overwrite: bool = False) -> str:
        name = clean_name(name)
        fx = [c for c in (*FX_COLUMNS, UID_COLUMN) if c in df.columns]   # tabela z Symulatora (React) pamięta kwotę i walutę z oferty oraz stały identyfikator zlecenia
        df = df[COLUMNS + fx].reset_index(drop=True)
        with self._conn() as c:
            tid = self._upsert_header(c, "orders", name, len(df), note, overwrite)
            rows = []
            for n, r in df.iterrows():
                vals = []
                for col in COLUMNS + fx:
                    v = r[col]
                    if col in DATE_COLS:
                        v = None if pd.isna(v) else pd.Timestamp(v).date().isoformat()
                    elif col in WINDOW_COLUMNS:
                        v = None if pd.isna(v) else pd.Timestamp(v).isoformat(timespec="seconds")
                    elif col in NUM_COLS or col in ("price_orig", "price_auto"):
                        v = None if pd.isna(v) else float(v)
                    else:
                        v = None if pd.isna(v) else str(v)
                    vals.append(v)
                rows.append((tid, n, *vals))
            cols = DB_COLS + fx
            c.executemany(f"INSERT INTO saved_orders (table_id, row_no, {', '.join(cols)}) "
                          f"VALUES ({','.join('?' * (2 + len(cols)))})", rows)
        return name

    def save_ranking(self, name: str, frame: pd.DataFrame, note: str = "", overwrite: bool = False) -> str:
        name = clean_name(name)
        with self._conn() as c:
            tid = self._upsert_header(c, "ranking", name, len(frame), note, overwrite)
            c.execute("INSERT INTO saved_rankings VALUES (?, ?)", (tid, frame.to_json(orient="split", force_ascii=False)))
        return name

    # ------------------------------------------------------------ odczyt
    def list_tables(self, kind: str) -> pd.DataFrame:
        with self._conn() as c:
            rows = c.execute("SELECT name, n_rows, created_at, updated_at, note FROM saved_tables "
                             "WHERE kind=? ORDER BY updated_at DESC, name", (kind,)).fetchall()
        return pd.DataFrame(rows, columns=["name", "n_rows", "created_at", "updated_at", "note"])

    def exists(self, kind: str, name: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM saved_tables WHERE kind=? AND name=?",
                             (kind, clean_name(name))).fetchone() is not None

    def load_orders(self, name: str, with_fx: bool = False) -> pd.DataFrame:
        """Zapisana tabela zleceń; ``with_fx`` dokłada kolumny z kwotą i walutą z oferty (Symulator w React przelicza po nich ceny po zmianie kursu)."""
        fx = [*FX_COLUMNS, UID_COLUMN] if with_fx else []
        with self._conn() as c:
            head = c.execute("SELECT id FROM saved_tables WHERE kind='orders' AND name=?", (name,)).fetchone()
            if not head:
                raise KeyError(name)
            rows = c.execute(f"SELECT {', '.join(DB_COLS + fx)} FROM saved_orders WHERE table_id=? ORDER BY row_no",
                             (head[0],)).fetchall()
        df = pd.DataFrame(rows, columns=COLUMNS + fx)
        for col in ("price_orig", "price_auto"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        for col in DATE_COLS:
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
            df[col] = df[col].where(df[col].notna(), None)
        for col in WINDOW_COLUMNS:
            df[col] = pd.to_datetime(df[col], errors="coerce")
        for col in NUM_COLS:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        for col in (*TEXT_COLUMNS, "status"):
            df[col] = df[col].fillna("")
        if UID_COLUMN in df.columns:
            df[UID_COLUMN] = df[UID_COLUMN].fillna("")
        return df

    def load_ranking(self, name: str) -> pd.DataFrame:
        with self._conn() as c:
            row = c.execute("SELECT r.payload FROM saved_rankings r JOIN saved_tables t ON t.id=r.table_id "
                            "WHERE t.kind='ranking' AND t.name=?", (name,)).fetchone()
        if not row:
            raise KeyError(name)
        return pd.read_json(io.StringIO(row[0]), orient="split")

    def delete(self, kind: str, name: str) -> bool:
        with self._conn() as c:
            return c.execute("DELETE FROM saved_tables WHERE kind=? AND name=?", (kind, name)).rowcount > 0

    # ------------------------------------------------------------ historia ofert
    @staticmethod
    def _fingerprint(r) -> str:
        def n(v):
            return "" if pd.isna(v) else f"{float(v):.2f}"
        parts = [str(r["start_country"]), str(r["start_postal"]), str(r["end_country"]), str(r["end_postal"]),
                 "" if pd.isna(r["load_date"]) else str(pd.Timestamp(r["load_date"]).date()),
                 n(r["weight_t"]), n(r["ldm"]), n(r["price_eur"]), str(r.get("client", "") or "")]
        return hashlib.sha1("|".join(p.strip().lower() for p in parts).encode()).hexdigest()

    def record_offers(self, df: pd.DataFrame, seen_at: str | None = None) -> dict:
        """Zapisuje oferty do historii. Ta sama oferta (trasa, data, ładunek, cena, zleceniodawca) wklejona
        ponownie nie tworzy duplikatu - zwiększa licznik i datę ostatniego widzenia."""
        now = seen_at or datetime.now().isoformat(timespec="seconds")
        new = repeated = 0
        with self._conn() as c:
            for _, r in df.iterrows():
                fp = self._fingerprint(r)
                win = {col: (None if col not in r.index or pd.isna(r[col]) else pd.Timestamp(r[col]).isoformat(timespec="seconds")) for col in WINDOW_COLUMNS}
                if c.execute("UPDATE offer_history SET last_seen_at=?, seen_count=seen_count+1, "          # okna załadunku/rozładunku uzupełniamy w starszych wpisach (bez okien)
                             + ", ".join(f"{col}=COALESCE({col}, ?)" for col in WINDOW_COLUMNS) + " WHERE fingerprint=?",
                             (now, *win.values(), fp)).rowcount:
                    repeated += 1
                    continue
                vals = {}
                for col in ("source", "start_country", "start_postal", "start_city", "end_country", "end_postal",
                            "end_city", "client", "load_type", "vehicles", "body", "extras", "description"):
                    vals[col] = "" if pd.isna(r.get(col)) else str(r.get(col))
                for col in DATE_COLS:
                    vals[col] = None if pd.isna(r[col]) else pd.Timestamp(r[col]).date().isoformat()
                for col in NUM_COLS:
                    vals[col] = None if pd.isna(r[col]) else float(r[col])
                vals.update(win)
                keys = list(vals)
                c.execute(f"INSERT INTO offer_history (fingerprint, first_seen_at, last_seen_at, {', '.join(keys)}) "
                          f"VALUES (?, ?, ?, {', '.join('?' * len(keys))})", (fp, now, now, *vals.values()))
                new += 1
        return {"new": new, "repeated": repeated}

    def history_count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM offer_history").fetchone()[0]

    def history_clients(self) -> list[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute(
                "SELECT client FROM offer_history WHERE client <> '' GROUP BY client ORDER BY COUNT(*) DESC, client")]

    def history_countries(self) -> dict[str, list[str]]:
        """Kraje załadunku i rozładunku występujące w historii (do list filtrów; zapytanie po indeksie zamiast wczytywania całej historii)."""
        with self._conn() as c:
            return {side: [r[0] for r in c.execute(f"SELECT DISTINCT {side}_country FROM offer_history WHERE {side}_country <> '' ORDER BY 1")]
                    for side in ("start", "end")}

    def query_history(self, clients: list[str] | None = None, text: str = "", from_countries: list[str] | None = None,
                      to_countries: list[str] | None = None, date_from=None, date_to=None, outcome: str = "",
                      limit: int = 5000, with_uid: bool = False) -> pd.DataFrame:
        where, args = [], []
        if clients:
            where.append(f"client IN ({','.join('?' * len(clients))})")
            args += clients
        if text.strip():
            like = f"%{text.strip().lower()}%"
            where.append("(LOWER(client) LIKE ? OR LOWER(start_city) LIKE ? OR LOWER(end_city) LIKE ? "
                         "OR LOWER(start_postal) LIKE ? OR LOWER(end_postal) LIKE ?)")
            args += [like] * 5
        for col, vals in (("start_country", from_countries), ("end_country", to_countries)):
            if vals:
                where.append(f"{col} IN ({','.join('?' * len(vals))})")
                args += vals
        if date_from:
            where.append("substr(first_seen_at, 1, 10) >= ?")
            args.append(pd.Timestamp(date_from).date().isoformat())
        if date_to:
            where.append("substr(first_seen_at, 1, 10) <= ?")
            args.append(pd.Timestamp(date_to).date().isoformat())
        if outcome:
            where.append("outcome = ?")
            args.append(outcome)
        sql = "SELECT id, " + ("fingerprint AS uid, edited_at, " if with_uid else "") + "first_seen_at, last_seen_at, seen_count, source, client, start_country, start_postal, " \
              "start_city, end_country, end_postal, end_city, load_date, unload_date, load_from, load_to, unload_from, unload_to, " \
              "weight_t, ldm, distance_km, " \
              "price_eur, load_type, vehicles, body, extras, description, realized_price_eur, outcome, note " \
              "FROM offer_history"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY first_seen_at DESC, id DESC LIMIT ?"
        with self._conn() as c:
            cur = c.execute(sql, (*args, limit))
            df = pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])
        for col in DATE_COLS:
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
            df[col] = df[col].where(df[col].notna(), None)
        for col in WINDOW_COLUMNS:                       # okna załadunku i rozładunku z oferty (trafiają też do eksportu CSV i wracają przy ponownym wczytaniu pliku)
            df[col] = pd.to_datetime(df[col], errors="coerce")
        return df

    def update_history(self, changes: pd.DataFrame) -> int:
        """Zapisuje cenę zrealizowaną, wynik i notatkę (kolumny: id, realized_price_eur, outcome, note)."""
        n = 0
        with self._conn() as c:
            for r in changes.itertuples(index=False):
                price = None if pd.isna(r.realized_price_eur) else float(r.realized_price_eur)
                n += c.execute("UPDATE offer_history SET realized_price_eur=?, outcome=?, note=? WHERE id=?",
                               (price, r.outcome or "", r.note or "", int(r.id))).rowcount
        return n

    def delete_history(self, ids: list[int]) -> int:
        with self._conn() as c:
            return sum(c.execute("DELETE FROM offer_history WHERE id=?", (int(i),)).rowcount for i in ids)

    # ------------------------------------------------------------ jedna baza zleceń: poprawka zlecenia po stałym identyfikatorze (uid)
    # uid = odcisk pierwotnej oferty (``offer_history.fingerprint``), przeżywa edycje wartości. Poprawka trafia do historii ofert, zapisanych tabel,
    # puli zleceń (każdego formatu), wczytanych ofert stanu roboczego Symulatora i planów tras roboczych / w trakcie (zakończone są zamrożone).
    HISTORY_EDIT = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date",
                    "weight_t", "ldm", "distance_km", "price_eur", "load_type", "vehicles", "body", "extras", "description", *WINDOW_COLUMNS)

    @staticmethod
    def order_uid(row) -> str:
        """Stały identyfikator zlecenia z jego pierwotnych wartości (ten sam co odcisk w historii ofert)."""
        return Store._fingerprint(row)

    def history_row_by_uid(self, uid: str) -> dict | None:
        cols = ["id", "client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date",
                "weight_t", "ldm", "distance_km", "price_eur"]
        with self._conn() as c:
            row = c.execute(f"SELECT {', '.join(cols)} FROM offer_history WHERE fingerprint=?", (uid,)).fetchone()
        return dict(zip(cols, row)) if row else None

    def history_corrections(self, uids: list[str]) -> dict[str, dict]:
        """Poprawione ręcznie wiersze historii (``edited_at`` ustawione) dla podanych uid: ``{uid: {pole: wartość}}`` - przy ponownym wczytaniu tej samej oferty
        z giełdy poprawione wartości zastępują surowe (jedna baza zleceń: poprawka nie ginie przy kolejnym wklejeniu)."""
        uids = [u for u in dict.fromkeys(uids) if u]
        cols = ["client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date",
                "weight_t", "ldm", "distance_km", "price_eur"]
        out: dict[str, dict] = {}
        with self._conn() as c:
            for i in range(0, len(uids), 400):
                chunk = uids[i:i + 400]
                for row in c.execute(f"SELECT fingerprint, {', '.join(cols)} FROM offer_history WHERE edited_at IS NOT NULL AND fingerprint IN ({','.join('?' * len(chunk))})", chunk):
                    out[row[0]] = dict(zip(cols, row[1:]))
        return out

    def history_patch(self, uid: str, patch: dict, by: str = "") -> int:
        """Poprawia wiersz historii ofert o danym uid (``HISTORY_EDIT``); zapamiętuje, kto i kiedy. Zwraca liczbę zmienionych wierszy (0 albo 1)."""
        cols = {k: v for k, v in patch.items() if k in self.HISTORY_EDIT}
        if not uid or not cols:
            return 0
        vals = []
        for k, v in cols.items():
            if k in WINDOW_COLUMNS:
                v = None if v is None or pd.isna(v) else pd.Timestamp(v).isoformat(timespec="seconds")
            elif k in DATE_COLS:
                v = None if v is None or pd.isna(v) else pd.Timestamp(v).date().isoformat()
            elif k in NUM_COLS:
                v = None if v is None or pd.isna(v) else float(v)
            else:
                v = "" if v is None else str(v)
            vals.append(v)
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as c:
            return c.execute(f"UPDATE offer_history SET {', '.join(f'{k}=?' for k in cols)}, edited_at=?, edited_by=? WHERE fingerprint=?",
                             (*vals, now, by, uid)).rowcount

    def saved_orders_patch(self, uid: str, patch: dict) -> int:
        """Poprawia zlecenie o danym uid we wszystkich zapisanych tabelach zleceń. Zwraca liczbę zmienionych wierszy."""
        cols = {k: v for k, v in patch.items() if k in self.HISTORY_EDIT and k != "order_no"}
        if not uid or not cols:
            return 0
        vals = []
        for k, v in cols.items():
            if k in WINDOW_COLUMNS:
                v = None if v is None or pd.isna(v) else pd.Timestamp(v).isoformat(timespec="seconds")
            elif k in DATE_COLS:
                v = None if v is None or pd.isna(v) else pd.Timestamp(v).date().isoformat()
            elif k in NUM_COLS:
                v = None if v is None or pd.isna(v) else float(v)
            else:
                v = None if v is None else str(v)
            vals.append(v)
        with self._conn() as c:
            return c.execute(f"UPDATE saved_orders SET {', '.join(f'{k}=?' for k in cols)} WHERE uid=?", (*vals, uid)).rowcount

    def pool_patch_uid(self, uid: str, make_patch, skip_owner: str | None = None) -> int:
        """Poprawia zlecenie o danym uid w puli zleceń każdego formatu (poza ``skip_owner`` - tę pulę zmienił już wywołujący). Zwraca liczbę wierszy."""
        n = 0
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            for owner, data in c.execute("SELECT owner, data FROM pool_orders").fetchall():
                if owner == skip_owner or uid not in data:
                    continue
                try:
                    recs = json.loads(data)
                except ValueError:
                    continue
                hits = [r for r in recs if isinstance(r, dict) and r.get("uid") == uid]
                for r in hits:
                    r.update(make_patch(r))
                if hits:
                    c.execute("UPDATE pool_orders SET data=? WHERE owner=?", (json.dumps(recs, ensure_ascii=False), owner))
                    n += len(hits)
        return n

    def workspaces_patch_uid(self, uid: str, make_patch, skip_key: str | None = None) -> int:
        """To samo dla wczytanych ofert stanów roboczych Symulatora (``base`` w ``sim_ws:<format>``); zmieniony stan dostaje nowy ``rev``."""
        import uuid
        n = 0
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            for key, value in c.execute("SELECT key, value FROM meta WHERE key LIKE 'sim_ws:%'").fetchall():
                if key == f"sim_ws:{skip_key}" or uid not in (value or ""):
                    continue
                try:
                    data = json.loads(value)
                except ValueError:
                    continue
                base = data.get("base")
                hits = [r for r in base if isinstance(r, dict) and r.get("uid") == uid] if isinstance(base, list) else []
                for r in hits:
                    r.update(make_patch(r))
                if hits:
                    data["rev"] = uuid.uuid4().hex
                    c.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(data, ensure_ascii=False, default=str), key))
                    n += len(hits)
        return n

    def plans_patch_uid(self, uid: str, make_patch, by: str = "", skip_variant: int | None = None) -> int:
        """Poprawia zlecenie o danym uid w planach tras roboczych i w trakcie (zakończone są zamrożone). Wariant zmienia się tylko wtedy, gdy wartości
        naprawdę się różnią (wersja rośnie o 1, więc otwarty Kalkulator zobaczy zmianę). ``skip_variant`` - wariant, który zmienił wywołujący."""
        now = datetime.now().isoformat(timespec="seconds")
        n = 0
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            rows = c.execute("SELECT v.id, v.route_id, v.data FROM variants v JOIN routes r ON r.id = v.route_id "
                             "WHERE r.status != 'done' AND instr(v.data, ?) > 0", (uid,)).fetchall()
            for vid, route_id, data in rows:
                if vid == skip_variant:
                    continue
                try:
                    plan = json.loads(data)
                except ValueError:
                    continue
                changed = 0
                for o in plan.get("orders", []):
                    if isinstance(o, dict) and o.get("uid") == uid:
                        patch = make_patch(o)
                        if any(o.get(k) != v for k, v in patch.items()):
                            o.update(patch)
                            changed += 1
                if changed:
                    c.execute("UPDATE variants SET data=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
                              (json.dumps(plan, ensure_ascii=False, default=str), now, by, vid))
                    c.execute("UPDATE routes SET updated_at=? WHERE id=?", (now, route_id))
                    n += changed
        return n

    def log_order_changes(self, uid: str, changes: list[tuple], by: str = "", origin: str = "") -> int:
        """Dziennik zmian: ``changes`` = lista ``(pole, było, jest)``; zapisuje tylko to, co naprawdę się różni."""
        now = datetime.now().isoformat(timespec="seconds")
        rows = [(uid, now, by, origin, f, None if o is None else str(o), None if n is None else str(n)) for f, o, n in changes if o != n]
        if not rows:
            return 0
        with self._conn() as c:
            c.executemany("INSERT INTO order_changes (uid, ts, by, origin, field, old, new) VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def order_changes(self, uid: str, limit: int = 200) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT ts, by, origin, field, old, new FROM order_changes WHERE uid=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()
        return [dict(zip(("ts", "by", "origin", "field", "old", "new"), r)) for r in rows]

    # ------------------------------------------------------------ pojazdy
    VEHICLE_COLS = ("name", "note", "body", "max_ldm", "max_weight_t", "start_country", "start_postal", "start_city")

    def vehicles(self, active_only: bool = True) -> pd.DataFrame:
        with self._conn() as c:
            q = "SELECT id, name, note, body, max_ldm, max_weight_t, start_country, start_postal, start_city, active " \
                "FROM vehicles" + (" WHERE active=1" if active_only else "") + " ORDER BY name COLLATE NOCASE"
            return pd.read_sql_query(q, c)

    def save_vehicle(self, vehicle_id: int | None = None, **fields) -> int:
        """Dodaje pojazd (vehicle_id=None) albo aktualizuje istniejący. Nazwa jest unikalna."""
        data = {k: fields[k] for k in self.VEHICLE_COLS if k in fields}
        if "name" in data:
            data["name"] = clean_name(data["name"]).strip()
        for k in ("start_country", "start_postal"):
            if k in data:
                data[k] = (data[k] or "").strip().upper() if k == "start_country" else (data[k] or "").strip()
        now = datetime.now().isoformat(timespec="seconds")
        try:
            with self._conn() as c:
                if vehicle_id is None:
                    if "name" not in data:
                        raise InvalidName("Podaj nazwę pojazdu.")
                    data.setdefault("max_ldm", MAX_LDM)                    # baza utworzona dawniej ma w kolumnie stary domyślny limit 13,6 / 24
                    data.setdefault("max_weight_t", MAX_T)
                    cols = list(data) + ["updated_at"]
                    cur = c.execute(f"INSERT INTO vehicles ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                    [*data.values(), now])
                    return cur.lastrowid
                sets = ", ".join(f"{k}=?" for k in data) + (", " if data else "") + "updated_at=?, active=1"
                c.execute(f"UPDATE vehicles SET {sets} WHERE id=?", [*data.values(), now, int(vehicle_id)])
                return int(vehicle_id)
        except sqlite3.IntegrityError as e:
            raise NameExists(data.get("name", "")) from e

    def retire_vehicle(self, vehicle_id: int) -> None:
        """Wycofanie z listy (plany zostają w bazie)."""
        with self._conn() as c:
            c.execute("UPDATE vehicles SET active=0 WHERE id=?", (int(vehicle_id),))

    def delete_vehicle(self, vehicle_id: int) -> None:
        """Trwale usuwa pojazd razem z jego planami (osobistymi i grupowymi)."""
        with self._conn() as c:
            c.execute("DELETE FROM plans WHERE vehicle_id=?", (int(vehicle_id),))
            c.execute("DELETE FROM archive_routes WHERE vehicle_id=?", (int(vehicle_id),))
            c.execute("DELETE FROM variants WHERE route_id IN (SELECT id FROM routes WHERE vehicle_id=?)", (int(vehicle_id),))
            c.execute("DELETE FROM routes WHERE vehicle_id=?", (int(vehicle_id),))
            c.execute("DELETE FROM vehicles WHERE id=?", (int(vehicle_id),))

    # ------------------------------------------------------------ plany (workspace)
    @staticmethod
    def _plan_row(row) -> dict:
        return {"id": row[0], "data": json.loads(row[1]), "version": row[2], "updated_at": row[3], "updated_by": row[4]}

    def get_plan(self, scope: str, owner: str, vehicle_id: int) -> dict | None:
        owner = owner if scope == "personal" else ""
        with self._conn() as c:
            row = c.execute("SELECT id, data, version, updated_at, updated_by FROM plans "
                            "WHERE scope=? AND owner=? AND vehicle_id=?", (scope, owner, int(vehicle_id))).fetchone()
        return self._plan_row(row) if row else None

    def save_plan(self, scope: str, owner: str, vehicle_id: int, data: dict, expected_version: int, by: str = "") -> int:
        """Zapisuje plan z kontrolą wersji (expected_version=0 dla nowego). Zwraca nową wersję;
        gdy w bazie jest już inna wersja - rzuca PlanConflict z bieżącym stanem."""
        owner = owner if scope == "personal" else ""
        now = datetime.now().isoformat(timespec="seconds")
        payload = json.dumps(data, ensure_ascii=False, default=str)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")           # blokada zapisu na czas porównania i zapisu wersji
            row = c.execute("SELECT id, data, version, updated_at, updated_by FROM plans "
                            "WHERE scope=? AND owner=? AND vehicle_id=?", (scope, owner, int(vehicle_id))).fetchone()
            if row is None:
                if expected_version:
                    raise PlanConflict(None)
                c.execute("INSERT INTO plans (scope, owner, vehicle_id, data, version, updated_at, updated_by) "
                          "VALUES (?,?,?,?,1,?,?)", (scope, owner, int(vehicle_id), payload, now, by))
                return 1
            if row[2] != expected_version:
                raise PlanConflict(self._plan_row(row))
            c.execute("UPDATE plans SET data=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
                      (payload, now, by, row[0]))
            return row[2] + 1

    def delete_plan(self, scope: str, owner: str, vehicle_id: int) -> None:
        owner = owner if scope == "personal" else ""
        with self._conn() as c:
            c.execute("DELETE FROM plans WHERE scope=? AND owner=? AND vehicle_id=?", (scope, owner, int(vehicle_id)))

    def plans_overview(self, scope: str, owner: str) -> dict[int, dict]:
        """{vehicle_id: {"n_orders", "updated_at", "updated_by"}} - do oznaczania pojazdów, które mają już plan."""
        owner = owner if scope == "personal" else ""
        out = {}
        with self._conn() as c:
            for vid, data, at, by in c.execute("SELECT vehicle_id, data, updated_at, updated_by FROM plans "
                                               "WHERE scope=? AND owner=?", (scope, owner)):
                try:
                    n = len(json.loads(data).get("orders", []))
                except ValueError:
                    n = 0
                out[vid] = {"n_orders": n, "updated_at": at, "updated_by": by}
        return out

    # ------------------------------------------------------------ formaty ustawień
    def list_formats(self) -> list[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT name FROM settings_formats ORDER BY name COLLATE NOCASE")]

    def get_format(self, name: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT data FROM settings_formats WHERE name=?", (name,)).fetchone()
        try:
            return json.loads(row[0]) if row else None
        except ValueError:
            return None

    def save_format(self, name: str, data: dict) -> str:
        name = clean_name(name)
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as c:
            c.execute("INSERT INTO settings_formats (name, data, updated_at) VALUES (?,?,?) "
                      "ON CONFLICT(name) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                      (name, json.dumps(data, ensure_ascii=False, default=str), now))
        return name

    # ------------------------------------------------------------ ustawienia wspólne (wszystkie konta i formaty)
    def get_global_settings(self) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key='global_settings'").fetchone()
        try:
            return json.loads(row[0]) if row else None
        except ValueError:
            return None

    def global_settings_rev(self) -> str:
        """Znacznik ostatniej zmiany (do wykrywania zmian zrobionych w innej sesji)."""
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key='global_settings_rev'").fetchone()
        return row[0] if row else ""

    def save_global_settings(self, data: dict) -> str:
        import uuid
        rev = uuid.uuid4().hex
        with self._conn() as c:
            c.execute("INSERT INTO meta (key, value) VALUES ('global_settings', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(data, ensure_ascii=False, default=str),))
            c.execute("INSERT INTO meta (key, value) VALUES ('global_settings_rev', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (rev,))
        return rev

    def delete_format(self, name: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM settings_formats WHERE name=?", (name,))

    # ------------------------------------------------------------ stan roboczy Symulatora (wczytane oferty, usunięcia, punkty)
    def get_sim_workspace(self, key: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key=?", (f"sim_ws:{key}",)).fetchone()
        try:
            return json.loads(row[0]) if row else None
        except ValueError:
            return None

    def save_sim_workspace(self, key: str, data: dict) -> str:
        """Zapisuje stan roboczy (jeden na format ustawień); zwraca nowy znacznik wersji (``rev``)."""
        import uuid
        rev = uuid.uuid4().hex
        payload = json.dumps({**data, "rev": rev}, ensure_ascii=False, default=str)
        with self._conn() as c:
            c.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (f"sim_ws:{key}", payload))
        return rev

    def prune_sim_workspaces(self, prefix: str, max_age_days: int = 14) -> int:
        """Usuwa stany robocze Symulatora (Streamlit, klucze ``prefix...``) nieruszane od ``max_age_days`` dni (każda karta przeglądarki ma własny)."""
        cutoff = (datetime.now() - timedelta(days=max_age_days)).isoformat(timespec="seconds")
        with self._conn() as c:
            return c.execute("DELETE FROM meta WHERE key LIKE ? AND json_extract(value, '$.saved_at') < ?", (f"sim_ws:{prefix}%", cutoff)).rowcount

    def delete_sim_workspace(self, key: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM meta WHERE key=?", (f"sim_ws:{key}",))

    # ------------------------------------------------------------ trasy i warianty (workspace)
    def list_routes(self, scope: str, owner: str, vehicle_id: int, status: str | None = None) -> list[dict]:
        """Trasy auta w kolejności jazdy (zakończone, w trakcie, robocze; w grupie wg ``seq``) - to na niej opiera się start kolejnej trasy
        (koniec poprzedniej). ``status`` zawęża do jednego statusu."""
        owner = owner if scope == "personal" else ""
        with self._conn() as c:
            rows = c.execute("SELECT id, code, seq, active_variant_id, note, created_at, status, started_at, finished_at, finished_by, driver FROM routes "
                             "WHERE scope=? AND owner=? AND vehicle_id=?" + (" AND status=?" if status else "") + f" ORDER BY {CHAIN_ORDER}",
                             (scope, owner, int(vehicle_id)) + ((status,) if status else ())).fetchall()
        return [{"id": r[0], "code": r[1], "seq": r[2], "active_variant_id": r[3], "note": r[4], "created_at": r[5], "status": r[6],
                 "started_at": r[7], "finished_at": r[8], "finished_by": r[9] or "", "driver": r[10] or ""} for r in rows]

    def get_route(self, route_id: int) -> dict | None:
        """Jedna trasa (z zakresem i pojazdem) albo None."""
        with self._conn() as c:
            r = c.execute("SELECT id, scope, owner, vehicle_id, code, seq, active_variant_id, note, created_at, status, started_at, finished_at, finished_by, driver "
                          "FROM routes WHERE id=?", (int(route_id),)).fetchone()
        if r is None:
            return None
        return {"id": r[0], "scope": r[1], "owner": r[2], "vehicle_id": r[3], "code": r[4], "seq": r[5], "active_variant_id": r[6], "note": r[7],
                "created_at": r[8], "status": r[9], "started_at": r[10], "finished_at": r[11], "finished_by": r[12] or "", "driver": r[13] or ""}

    # ------------------------------------------------------------ kierowcy
    def list_drivers(self, active_only: bool = True) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT id, name, active FROM drivers" + (" WHERE active=1" if active_only else "") + " ORDER BY name COLLATE NOCASE").fetchall()
        return [{"id": r[0], "name": r[1], "active": bool(r[2])} for r in rows]

    def add_driver(self, name: str) -> dict:
        """Dodaje kierowcę do listy (ta sama nazwa bez względu na wielkość liter = ten sam kierowca; usunięty wraca na listę)."""
        name = " ".join(str(name or "").split())
        if not name or len(name) > 60:
            raise ValueError("Podaj imię i nazwisko kierowcy (do 60 znaków).")
        with self._conn() as c:
            c.execute("INSERT INTO drivers (name, active, created_at) VALUES (?, 1, ?) ON CONFLICT(name) DO UPDATE SET active=1",
                      (name, datetime.now().isoformat(timespec="seconds")))
            r = c.execute("SELECT id, name, active FROM drivers WHERE name=?", (name,)).fetchone()
        return {"id": r[0], "name": r[1], "active": bool(r[2])}

    def remove_driver(self, driver_id: int) -> bool:
        """Zdejmuje kierowcę z listy wyboru; trasy, na których był wybrany, zachowują jego nazwę."""
        with self._conn() as c:
            return c.execute("UPDATE drivers SET active=0 WHERE id=?", (int(driver_id),)).rowcount > 0

    def set_route_driver(self, route_id: int, name: str) -> bool:
        """Kierowca trasy (puste = nie wybrano). Zmienia też wpis w archiwum, gdy trasa jest zakończona (kierowcę wolno poprawić po zakończeniu)."""
        name = " ".join(str(name or "").split())[:60]
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            n = c.execute("UPDATE routes SET driver=?, updated_at=? WHERE id=?", (name, datetime.now().isoformat(timespec="seconds"), int(route_id))).rowcount
            c.execute("UPDATE archive_routes SET driver=? WHERE route_id=?", (name, int(route_id)))
        return n > 0

    def create_route(self, scope: str, owner: str, vehicle_id: int, data: dict | None = None, by: str = "") -> tuple[int, int]:
        """Nowa trasa pojazdu z pierwszym wariantem. -> (id trasy, id wariantu)."""
        owner = owner if scope == "personal" else ""
        now = datetime.now().isoformat(timespec="seconds")
        payload = json.dumps(data if data is not None else {"name": "", "note": "", "orders": [], "stops": [], "vias": []},
                             ensure_ascii=False, default=str)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            code = self._next_route_code(c)
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM routes WHERE scope=? AND owner=? AND vehicle_id=?",
                            (scope, owner, int(vehicle_id))).fetchone()[0]
            rid = c.execute("INSERT INTO routes (scope, owner, vehicle_id, code, seq, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                            (scope, owner, int(vehicle_id), code, seq, now, now)).lastrowid
            vid = c.execute("INSERT INTO variants (route_id, seq, label, data, version, updated_at, updated_by) "
                            "VALUES (?,?,?,?,?,?,?)", (rid, 1, "Wariant 1", payload, 1, now, by)).lastrowid
            c.execute("UPDATE routes SET active_variant_id=? WHERE id=?", (vid, rid))
        return rid, vid

    def delete_route(self, route_id: int) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM archive_routes WHERE route_id=?", (int(route_id),))        # zlecenia archiwum znikają kaskadowo
            c.execute("DELETE FROM variants WHERE route_id=?", (int(route_id),))
            c.execute("DELETE FROM routes WHERE id=?", (int(route_id),))

    def move_route(self, route_id: int, delta: int) -> None:
        """Przesuwa trasę w kolejności pojazdu w obrębie jej statusu (delta -1 = wcześniej, +1 = później)."""
        with self._conn() as c:
            row = c.execute("SELECT scope, owner, vehicle_id, status FROM routes WHERE id=?", (int(route_id),)).fetchone()
            if not row:
                return
            ids = [r[0] for r in c.execute("SELECT id FROM routes WHERE scope=? AND owner=? AND vehicle_id=? AND status=? ORDER BY seq, id", row)]
            i = ids.index(int(route_id))
            j = i + delta
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
                for n, rid in enumerate(ids, start=1):
                    c.execute("UPDATE routes SET seq=? WHERE id=?", (n, rid))

    def reorder_route(self, route_id: int, index: int) -> None:
        """Przenosi trasę na wskazane miejsce (0 = pierwsza) w kolejności pojazdu, w obrębie jej statusu (``index`` liczy się wśród tras o tym
        samym statusie); pozostałe się przesuwają (przeciąganie wierszy)."""
        with self._conn() as c:
            row = c.execute("SELECT scope, owner, vehicle_id, status FROM routes WHERE id=?", (int(route_id),)).fetchone()
            if not row:
                return
            ids = [r[0] for r in c.execute("SELECT id FROM routes WHERE scope=? AND owner=? AND vehicle_id=? AND status=? ORDER BY seq, id", row)]
            ids.remove(int(route_id))
            ids.insert(max(0, min(int(index), len(ids))), int(route_id))
            for n, rid in enumerate(ids, start=1):
                c.execute("UPDATE routes SET seq=? WHERE id=?", (n, rid))

    def set_active_variant(self, route_id: int, variant_id: int) -> None:
        with self._conn() as c:
            c.execute("UPDATE routes SET active_variant_id=?, updated_at=? WHERE id=?",
                      (int(variant_id), datetime.now().isoformat(timespec="seconds"), int(route_id)))

    def list_variants(self, route_id: int) -> list[dict]:
        """Warianty trasy z liczbą zleceń. Liczbę liczy SQLite (``json_array_length``) - lista tras woła to dla każdej trasy co kilka sekund, a wczytywanie
        całych planów tylko po to, by je zliczyć, było najdroższą częścią odpytywania; przy uszkodzonym JSON-ie wracamy do wolniejszej drogi."""
        with self._conn() as c:
            try:
                rows = c.execute("SELECT id, seq, label, COALESCE(json_array_length(json_extract(data, '$.orders')), 0), version, updated_at, updated_by "
                                 "FROM variants WHERE route_id=? ORDER BY seq, id", (int(route_id),)).fetchall()
            except sqlite3.OperationalError:
                rows = None
            if rows is None:
                rows = c.execute("SELECT id, seq, label, data, version, updated_at, updated_by FROM variants WHERE route_id=? ORDER BY seq, id",
                                 (int(route_id),)).fetchall()
                counts = []
                for r in rows:
                    try:
                        counts.append(len(json.loads(r[3]).get("orders", [])))
                    except ValueError:
                        counts.append(0)
                rows = [(r[0], r[1], r[2], n, r[4], r[5], r[6]) for r, n in zip(rows, counts)]
        return [{"id": vid, "seq": seq, "label": label, "n_orders": n, "version": ver, "updated_at": upd, "updated_by": by}
                for vid, seq, label, n, ver, upd, by in rows]

    def get_variant(self, variant_id: int) -> dict | None:
        """Wariant z danymi planu; ``route_status`` i ``route_active`` to status trasy i jej wybrany wariant (do blokad edycji)."""
        with self._conn() as c:
            row = c.execute("SELECT v.id, v.route_id, v.label, v.data, v.version, v.updated_at, v.updated_by, r.status, r.active_variant_id "
                            "FROM variants v LEFT JOIN routes r ON r.id = v.route_id WHERE v.id=?", (int(variant_id),)).fetchone()
        if not row:
            return None
        return {"id": row[0], "route_id": row[1], "label": row[2], "data": json.loads(row[3]), "version": row[4],
                "updated_at": row[5], "updated_by": row[6], "route_status": row[7] or "draft", "route_active": row[8]}

    def add_variant(self, route_id: int, data: dict | None = None, label: str = "", by: str = "") -> int:
        now = datetime.now().isoformat(timespec="seconds")
        payload = json.dumps(data if data is not None else {"name": "", "note": "", "orders": [], "stops": [], "vias": []},
                             ensure_ascii=False, default=str)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            status = c.execute("SELECT status FROM routes WHERE id=?", (int(route_id),)).fetchone()
            if status is not None and status[0] != "draft":                 # warianty dokłada się tylko do trasy roboczej (w trakcie i zakończona mają jeden)
                raise Locked("Nowy wariant można dodać tylko do trasy roboczej.")
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM variants WHERE route_id=?", (int(route_id),)).fetchone()[0]
            vid = c.execute("INSERT INTO variants (route_id, seq, label, data, version, updated_at, updated_by) "
                            "VALUES (?,?,?,?,?,?,?)", (int(route_id), seq, label or f"Wariant {seq}", payload, 1, now, by)).lastrowid
            c.execute("UPDATE routes SET active_variant_id=COALESCE(active_variant_id, ?), updated_at=? WHERE id=?",
                      (vid, now, int(route_id)))
        return vid

    def save_variant(self, variant_id: int, data: dict, expected_version: int, by: str = "") -> int:
        """Zapis wariantu z kontrolą wersji (jak ``save_plan``). Zwraca nową wersję albo rzuca PlanConflict."""
        now = datetime.now().isoformat(timespec="seconds")
        payload = json.dumps(data, ensure_ascii=False, default=str)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT id, route_id, label, data, version, updated_at, updated_by FROM variants WHERE id=?",
                            (int(variant_id),)).fetchone()
            if row is None:
                raise PlanConflict(None)
            if row[4] != expected_version:
                raise PlanConflict({"id": row[0], "route_id": row[1], "label": row[2], "data": json.loads(row[3]),
                                    "version": row[4], "updated_at": row[5], "updated_by": row[6]})
            c.execute("UPDATE variants SET data=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
                      (payload, now, by, int(variant_id)))
            c.execute("UPDATE routes SET updated_at=? WHERE id=?", (now, row[1]))
            return row[4] + 1

    def save_variants(self, changes: list[tuple[int, dict, int]], by: str = "") -> list[int]:
        """Zapis kilku wariantów naraz (``(id, plan, oczekiwana wersja)``): wszystkie albo żaden. Przy niezgodnej wersji któregokolwiek
        rzuca PlanConflict i nic nie zapisuje (przenoszenie zlecenia między trasami nie może zgubić ani zdublować zlecenia)."""
        now = datetime.now().isoformat(timespec="seconds")
        out = []
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            for variant_id, data, expected in changes:
                row = c.execute("SELECT id, route_id, label, data, version, updated_at, updated_by FROM variants WHERE id=?",
                                (int(variant_id),)).fetchone()
                if row is None:
                    raise PlanConflict(None)
                if row[4] != expected:
                    raise PlanConflict({"id": row[0], "route_id": row[1], "label": row[2], "data": json.loads(row[3]),
                                        "version": row[4], "updated_at": row[5], "updated_by": row[6]})
                c.execute("UPDATE variants SET data=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
                          (json.dumps(data, ensure_ascii=False, default=str), now, by, int(variant_id)))
                c.execute("UPDATE routes SET updated_at=? WHERE id=?", (now, row[1]))
                out.append(row[4] + 1)
        return out

    def rename_variant(self, variant_id: int, label: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE variants SET label=? WHERE id=?", (" ".join(label.split())[:60], int(variant_id)))

    def delete_variant(self, variant_id: int) -> bool:
        """Usuwa wariant; ostatniego wariantu trasy nie usuwamy (zwraca False). Aktywny zastępuje pierwszy z pozostałych."""
        with self._conn() as c:
            row = c.execute("SELECT route_id FROM variants WHERE id=?", (int(variant_id),)).fetchone()
            if not row:
                return False
            others = [r[0] for r in c.execute("SELECT id FROM variants WHERE route_id=? AND id<>? ORDER BY seq, id", (row[0], int(variant_id)))]
            if not others:
                return False
            c.execute("DELETE FROM variants WHERE id=?", (int(variant_id),))
            c.execute("UPDATE routes SET active_variant_id=? WHERE id=? AND (active_variant_id IS NULL OR active_variant_id=?)",
                      (others[0], row[0], int(variant_id)))
        return True

    # ------------------------------------------------------------ status trasy (robocza / w trakcie / zakończona) i archiwum
    @staticmethod
    def _end_of_chain(c, scope: str, owner: str, vehicle_id: int) -> int:
        """Najwyższy ``seq`` tras auta + 1: trasa, która zmienia status, ląduje na końcu swojej nowej grupy (a zakończona - jako ostatnio zakończona)."""
        return c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM routes WHERE scope=? AND owner=? AND vehicle_id=?",
                         (scope, owner, int(vehicle_id))).fetchone()[0]

    def set_route_status(self, route_id: int, status: str, expect: tuple[str, ...], by: str = "", variant_id: int | None = None) -> dict:
        """Zmienia status trasy (robocza <-> w trakcie, zakończona -> robocza/w trakcie) atomowo: ``expect`` = dozwolone dotychczasowe statusy
        (inaczej ``StatusConflict``). ``variant_id`` ustawia wybrany wariant (musi należeć do trasy). Przejście z „zakończona” kasuje wpis w archiwum.
        Zwraca trasę po zmianie. Zakończenie trasy robi ``finish_route`` (razem z zapisem do archiwum)."""
        if status not in STATUSES or status == "done":
            raise ValueError("status: draft albo active (zakończenie: finish_route)")
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT scope, owner, vehicle_id, status, started_at FROM routes WHERE id=?", (int(route_id),)).fetchone()
            if row is None:
                raise StatusConflict(None)
            scope, owner, vehicle_id, current, started = row
            if current not in expect:
                raise StatusConflict(current)
            if variant_id is not None:
                if c.execute("SELECT 1 FROM variants WHERE id=? AND route_id=?", (int(variant_id), int(route_id))).fetchone() is None:
                    raise ValueError("Ten wariant nie należy do trasy.")
                c.execute("UPDATE routes SET active_variant_id=? WHERE id=?", (int(variant_id), int(route_id)))
            c.execute("UPDATE routes SET status=?, started_at=?, finished_at=NULL, finished_by='', seq=?, updated_at=? WHERE id=?",
                      (status, (started or now) if status == "active" else None, self._end_of_chain(c, scope, owner, vehicle_id), now, int(route_id)))
            c.execute("DELETE FROM archive_routes WHERE route_id=?", (int(route_id),))        # trasa przestaje być zakończona -> wypada z archiwum
        return self.get_route(route_id)

    ARCHIVE_ROUTE_COLS = ("code", "scope", "owner", "vehicle_id", "vehicle", "variant_id", "variant_label", "n_variants", "format_name", "started_at",
                          "finished_at", "finished_by", "start_date", "end_date", "from_place", "to_place", "n_orders", "n_cancelled", "days", "km",
                          "loaded_km", "empty_km", "drive_h", "freight_eur", "extra_eur", "revenue_eur", "cost_eur", "fuel_eur", "tolls_eur",
                          "labor_eur", "fees_eur", "idle_eur", "profit_eur", "margin_pct", "profit_per_km", "profit_per_day", "peak_ldm",
                          "peak_weight_t", "max_ldm", "max_weight_t", "evaluated", "routing_ok", "in_windows", "late_h", "driver")
    ARCHIVE_ORDER_COLS = ("pos", "order_code", "order_id", "client", "dispatcher", "from_country", "from_postal", "from_city", "to_country", "to_postal",
                          "to_city", "load_date", "unload_date", "ldm", "weight_t", "km", "price_eur", "extra_eur", "total_eur", "cancelled", "estimated",
                          "cost_eur", "fuel_eur", "tolls_eur", "fees_eur", "margin_eur", "margin_per_km", "rate_per_km", "pay_status", "pay_term_days",
                          "pay_due", "note")

    def _write_archive(self, c, route_id: int, record: dict, orders: list[dict], sheet: dict, plan: dict, assumptions: dict | None,
                       countries: list[dict] | None = None) -> None:
        c.execute("DELETE FROM archive_routes WHERE route_id=?", (int(route_id),))                 # zlecenia archiwum znikają kaskadowo
        cols = ("route_id",) + self.ARCHIVE_ROUTE_COLS + ("assumptions", "sheet", "plan", "archived_at")
        vals = [int(route_id)] + [record.get(k) for k in self.ARCHIVE_ROUTE_COLS] + [
            json.dumps(assumptions, ensure_ascii=False) if assumptions else None, json.dumps(sheet, ensure_ascii=False, default=str),
            json.dumps(plan, ensure_ascii=False, default=str), datetime.now().isoformat(timespec="seconds")]
        c.execute(f"INSERT INTO archive_routes ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        ocols = ("route_id",) + self.ARCHIVE_ORDER_COLS
        c.executemany(f"INSERT INTO archive_orders ({','.join(ocols)}) VALUES ({','.join('?' * len(ocols))})",
                      [[int(route_id)] + [o.get(k) for k in self.ARCHIVE_ORDER_COLS] for o in orders])
        c.executemany("INSERT INTO archive_countries (route_id, cc, km, tolls_eur, fuel_eur) VALUES (?,?,?,?,?)",
                      [(int(route_id), r["cc"], r.get("km"), r.get("tolls_eur"), r.get("fuel_eur")) for r in countries or []])

    def finish_route(self, route_id: int, variant_id: int, by: str, expect: tuple[str, ...], record: dict, orders: list[dict], sheet: dict,
                     plan: dict, assumptions: dict | None = None, expected_version: int | None = None, countries: list[dict] | None = None) -> dict:
        """Kończy trasę: status „zakończona” z wybranym wariantem końcowym i zapis do archiwum (rekord trasy, jej zlecenia i zamrożona migawka
        ``sheet`` + ``plan``) w jednej transakcji. ``record`` musi mieć ``finished_at``; ``expect`` = dozwolone dotychczasowe statusy;
        ``expected_version`` = wersja wariantu, z której policzono migawkę (inna wersja = ``PlanConflict``: ktoś zmienił plan w trakcie liczenia)."""
        now = record.get("finished_at") or datetime.now().isoformat(timespec="seconds")
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT scope, owner, vehicle_id, status, started_at FROM routes WHERE id=?", (int(route_id),)).fetchone()
            if row is None:
                raise StatusConflict(None)
            scope, owner, vehicle_id, current, started = row
            if current not in expect:
                raise StatusConflict(current)
            vr = c.execute("SELECT id, route_id, label, data, version, updated_at, updated_by FROM variants WHERE id=? AND route_id=?",
                           (int(variant_id), int(route_id))).fetchone()
            if vr is None:
                raise ValueError("Ten wariant nie należy do trasy.")
            if expected_version is not None and vr[4] != expected_version:
                raise PlanConflict({"id": vr[0], "route_id": vr[1], "label": vr[2], "data": json.loads(vr[3]), "version": vr[4],
                                    "updated_at": vr[5], "updated_by": vr[6]})
            c.execute("UPDATE routes SET status='done', active_variant_id=?, finished_at=?, finished_by=?, seq=?, updated_at=? WHERE id=?",
                      (int(variant_id), now, by, self._end_of_chain(c, scope, owner, vehicle_id), now, int(route_id)))
            self._write_archive(c, route_id, {**record, "started_at": started, "finished_at": now, "finished_by": by}, orders, sheet, plan, assumptions, countries)
        return self.get_route(route_id)

    def update_archive(self, route_id: int, sheet: dict, plan: dict, orders: list[dict]) -> bool:
        """Poprawia w archiwum to, co wolno zmienić po zakończeniu trasy (płatności, dyspozytor, uwagi): migawkę ``sheet`` i ``plan`` oraz kolumny
        płatności zleceń (dopasowanie po ``pos``). Liczby trasy (koszty, km, przychód) zostają zamrożone. Zwraca, czy trasa jest w archiwum."""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM archive_routes WHERE route_id=?", (int(route_id),)).fetchone() is None:
                return False
            c.execute("UPDATE archive_routes SET sheet=?, plan=? WHERE route_id=?",
                      (json.dumps(sheet, ensure_ascii=False, default=str), json.dumps(plan, ensure_ascii=False, default=str), int(route_id)))
            for o in orders:
                c.execute("UPDATE archive_orders SET dispatcher=?, pay_status=?, pay_term_days=?, pay_due=?, note=? WHERE route_id=? AND pos=?",
                          (o.get("dispatcher"), o.get("pay_status"), o.get("pay_term_days"), o.get("pay_due"), o.get("note"), int(route_id), o["pos"]))
        return True

    def get_archive_snapshot(self, route_id: int) -> tuple[dict, dict] | None:
        """(arkusz, plan) zamrożone przy zakończeniu trasy albo None, gdy trasy nie ma w archiwum."""
        with self._conn() as c:
            row = c.execute("SELECT sheet, plan FROM archive_routes WHERE route_id=?", (int(route_id),)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0]), json.loads(row[1])
        except ValueError:
            return None

    def done_sheets(self, scope: str, owner: str, vehicle_id: int) -> dict[int, dict]:
        """{id trasy: zamrożony arkusz} zakończonych tras auta (z archiwum)."""
        owner = owner if scope == "personal" else ""
        out: dict[int, dict] = {}
        with self._conn() as c:
            for rid, sheet in c.execute("SELECT a.route_id, a.sheet FROM archive_routes a JOIN routes r ON r.id = a.route_id "
                                        "WHERE r.scope=? AND r.owner=? AND r.vehicle_id=? AND r.status='done'", (scope, owner, int(vehicle_id))):
                try:
                    out[rid] = json.loads(sheet)
                except ValueError:
                    continue
        return out

    def archive_routes(self, scope: str, owner: str, vehicle_id: int | None = None, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        """Rekordy archiwum (kolumny płaskie, bez migawki) zakończonych tras trybu pracy, od najnowszej; opcjonalnie jedno auto i zakres dat
        zakończenia (RRRR-MM-DD)."""
        owner = owner if scope == "personal" else ""
        sql = "SELECT route_id, " + ", ".join(self.ARCHIVE_ROUTE_COLS) + ", archived_at, assumptions FROM archive_routes WHERE scope=? AND owner=?"
        args: list = [scope, owner]
        if vehicle_id is not None:
            sql += " AND vehicle_id=?"
            args.append(int(vehicle_id))
        if date_from:
            sql += " AND substr(finished_at,1,10) >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND substr(finished_at,1,10) <= ?"
            args.append(date_to)
        sql += " ORDER BY finished_at DESC, route_id DESC"
        with self._conn() as c:
            rows = c.execute(sql, args).fetchall()
        keys = ("route_id",) + self.ARCHIVE_ROUTE_COLS + ("archived_at",)
        out = []
        for r in rows:
            rec = dict(zip(keys, r[:-1]))
            try:
                rec["assumptions"] = json.loads(r[-1]) if r[-1] else None
            except ValueError:
                rec["assumptions"] = None
            out.append(rec)
        return out

    def archive_countries(self, route_ids: list[int]) -> list[dict]:
        """Kilometry, myto i paliwo zakończonych tras w krajach (po trasie, od kraju z największą liczbą km)."""
        out = []
        with self._conn() as c:
            for i in range(0, len(route_ids), 500):
                chunk = [int(x) for x in route_ids[i:i + 500]]
                rows = c.execute(f"SELECT route_id, cc, km, tolls_eur, fuel_eur FROM archive_countries WHERE route_id IN ({','.join('?' * len(chunk))}) "
                                 "ORDER BY route_id, km DESC", chunk).fetchall()
                out += [dict(zip(("route_id", "cc", "km", "tolls_eur", "fuel_eur"), r)) for r in rows]
        return out

    def archive_orders(self, route_ids: list[int]) -> list[dict]:
        """Zlecenia z archiwum podanych tras (po trasie i kolejności w trasie)."""
        if not route_ids:
            return []
        out = []
        with self._conn() as c:
            for i in range(0, len(route_ids), 500):                                              # limit zmiennych SQLite
                chunk = [int(x) for x in route_ids[i:i + 500]]
                rows = c.execute(f"SELECT route_id, {', '.join(self.ARCHIVE_ORDER_COLS)} FROM archive_orders WHERE route_id IN ({','.join('?' * len(chunk))}) "
                                 "ORDER BY route_id, pos", chunk).fetchall()
                out += [dict(zip(("route_id",) + self.ARCHIVE_ORDER_COLS, r)) for r in rows]
        return out

    def routes_overview(self, scope: str, owner: str) -> dict[int, dict]:
        """{pojazd: {"n_routes" (robocze i w trakcie), "n_done" (zakończone), "n_orders" (w aktywnych wariantach tras niezakończonych),
        "updated_at", "updated_by"}} - do listy pojazdów."""
        owner = owner if scope == "personal" else ""
        out: dict[int, dict] = {}
        with self._conn() as c:
            for vid, rid, active, status in c.execute("SELECT vehicle_id, id, active_variant_id, status FROM routes WHERE scope=? AND owner=?", (scope, owner)).fetchall():
                o = out.setdefault(vid, {"n_routes": 0, "n_done": 0, "n_orders": 0, "updated_at": "", "updated_by": ""})
                if status == "done":
                    o["n_done"] += 1
                    continue
                o["n_routes"] += 1
                row = c.execute("SELECT data, updated_at, updated_by FROM variants WHERE id=?", (active,)).fetchone() if active else None
                if row:
                    try:
                        o["n_orders"] += len(json.loads(row[0]).get("orders", []))
                    except ValueError:
                        pass
                    if row[1] > o["updated_at"]:
                        o["updated_at"], o["updated_by"] = row[1], row[2]
        return out

    # ------------------------------------------------------------ pula zleceń z wyszukiwania (dla Kalkulatora)
    POOL_FIELDS = ("id", "uid", "client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
                   "start_lat", "start_lon", "end_lat", "end_lon", "load_date", "unload_date", "load_from", "load_to",
                   "unload_from", "unload_to", "weight_t", "ldm", "price_eur", "price_used_eur", "distance_km", "distance_est_km",
                   "profit_single_eur", "price_kind", "price_note", "price_rule",
                   "load_type", "description", "note", "swapped")

    def save_pool(self, owner: str, orders: pd.DataFrame) -> int:
        """Zapamiętuje zlecenia z ostatniego wyszukiwania danego użytkownika (formatu) - Kalkulator dodaje z nich zlecenia do tras.
        Symulator (Streamlit) i Kalkulator (API) to osobne procesy/sesje, więc pula leży w bazie."""
        cols = [c for c in self.POOL_FIELDS if c in orders.columns]
        recs = json.loads(orders[cols].to_json(orient="records", date_format="iso", force_ascii=False))
        with self._conn() as c:
            c.execute("INSERT INTO pool_orders (owner, saved_at, data) VALUES (?,?,?) "
                      "ON CONFLICT(owner) DO UPDATE SET saved_at=excluded.saved_at, data=excluded.data",
                      (owner, datetime.now().isoformat(timespec="seconds"), json.dumps(recs, ensure_ascii=False)))
        return len(recs)

    @staticmethod
    def _codes(row: dict) -> tuple:
        """Kraje i kody załadunku i rozładunku zlecenia - to, po czym poznajemy, że wiersz listy to to samo zlecenie co w trasie (numery zleceń
        powtarzają się między wczytaniami ofert, więc sam numer nie wystarcza)."""
        g = lambda k: str(row.get(k) or "").strip()
        return (g("start_country").upper(), g("start_postal"), g("end_country").upper(), g("end_postal"))

    def patch_pool_order(self, owner: str, order_id: str, expect: dict, make_patch) -> bool:
        """Poprawia jedno zlecenie w puli zleceń Symulatora (``pool_orders``) - np. po edycji w Kalkulatorze. ``expect`` = kody zlecenia sprzed zmiany
        (wiersz musi mieć ten sam numer i kody), ``make_patch(wiersz) -> {pole: wartość}``. Zwraca, czy coś zmieniono."""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT data FROM pool_orders WHERE owner=?", (owner,)).fetchone()
            if not row:
                return False
            try:
                recs = json.loads(row[0])
            except ValueError:
                return False
            hit = next((r for r in recs if r.get("id") == order_id and self._codes(r) == self._codes(expect)), None)
            if hit is None:
                return False
            hit.update(make_patch(hit))
            c.execute("UPDATE pool_orders SET data=? WHERE owner=?", (json.dumps(recs, ensure_ascii=False), owner))
        return True

    def patch_sim_workspace_order(self, key: str, order_id: str, expect: dict, make_patch) -> bool:
        """To samo dla wczytanych ofert stanu roboczego Symulatora (``base`` w ``sim_ws:<format>``): zmiana dostaje nowy ``rev``, więc otwarty Symulator
        przyjmie ją po powrocie do okna (jeśli nie ma własnych niezapisanych zmian)."""
        import uuid
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT value FROM meta WHERE key=?", (f"sim_ws:{key}",)).fetchone()
            if not row:
                return False
            try:
                data = json.loads(row[0])
            except ValueError:
                return False
            base = data.get("base")
            hit = next((r for r in base if isinstance(r, dict) and r.get("id") == order_id and self._codes(r) == self._codes(expect)), None) \
                if isinstance(base, list) else None
            if hit is None:
                return False
            hit.update(make_patch(hit))
            data["rev"] = uuid.uuid4().hex
            c.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(data, ensure_ascii=False, default=str), f"sim_ws:{key}"))
        return True

    def get_pool(self, owner: str) -> tuple[list[dict], str]:
        with self._conn() as c:
            row = c.execute("SELECT data, saved_at FROM pool_orders WHERE owner=?", (owner,)).fetchone()
        if not row:
            return [], ""
        try:
            return json.loads(row[0]), row[1]
        except ValueError:
            return [], row[1]

    # ------------------------------------------------------------ zapisane widoki tabeli (kolumny, filtry, sortowanie) użytkownika
    def list_views(self, owner: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT name, data, is_default FROM table_views WHERE owner=? ORDER BY name COLLATE NOCASE", (owner,)).fetchall()
        out = []
        for name, data, dflt in rows:
            try:
                out.append({"name": name, "data": json.loads(data), "is_default": bool(dflt)})
            except ValueError:
                continue
        return out

    def save_view(self, owner: str, name: str, data: dict, is_default: bool = False) -> str:
        name = clean_name(name).strip()
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as c:
            if is_default:
                c.execute("UPDATE table_views SET is_default=0 WHERE owner=?", (owner,))
            old = c.execute("SELECT is_default FROM table_views WHERE owner=? AND name=?", (owner, name)).fetchone()
            keep = bool(old[0]) if old else False
            c.execute("INSERT INTO table_views (owner, name, data, is_default, updated_at) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(owner, name) DO UPDATE SET data=excluded.data, is_default=excluded.is_default, updated_at=excluded.updated_at",
                      (owner, name, json.dumps(data, ensure_ascii=False), 1 if (is_default or keep) else 0, now))
        return name

    def set_default_view(self, owner: str, name: str | None) -> None:
        """Widok domyślny (stosowany po wejściu na stronę); ``None`` = brak domyślnego."""
        with self._conn() as c:
            c.execute("UPDATE table_views SET is_default=0 WHERE owner=?", (owner,))
            if name:
                c.execute("UPDATE table_views SET is_default=1 WHERE owner=? AND name=?", (owner, name))

    def delete_view(self, owner: str, name: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM table_views WHERE owner=? AND name=?", (owner, name))
