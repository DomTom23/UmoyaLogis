"""Lokalna baza kodów pocztowych (GeoNames) i kontrola poprawności współrzędnych.

* ``plausible`` / ``repair`` - czy współrzędne w ogóle leżą w danym kraju (prostokąty otaczające krajów); odfiltrowują błędne dane
  z usług online i z ręcznych wpisów (np. zamienione miejscami szerokość i długość, które dają punkt na Antarktydzie).
* ``PostalDB`` - plik SQLite z kodami i współrzędnymi, zbudowany skryptem ``scripts/build_postal_db.py`` z danych GeoNames
  (CC-BY 4.0, https://download.geonames.org/export/zip/). Ma pierwszeństwo przed usługami online, działa też bez internetu.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional



def haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Odległość w linii prostej (własna kopia, żeby moduł nie zależał od ``ltl.geo`` - ten importuje ``postal``)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))

# (lat_min, lat_max, lon_min, lon_max) - ze sporym zapasem; kraje z wyspami mają kilka prostokątów
COUNTRY_BOXES: dict[str, list[tuple[float, float, float, float]]] = {
    "AL": [(39.5, 42.8, 19.1, 21.2)], "AT": [(46.2, 49.2, 9.4, 17.3)], "BA": [(42.4, 45.4, 15.6, 19.8)],
    "BE": [(49.4, 51.6, 2.5, 6.5)], "BG": [(41.1, 44.4, 22.2, 28.8)], "BY": [(51.1, 56.3, 23.0, 32.9)],
    "CH": [(45.7, 48.0, 5.8, 10.7)], "CY": [(34.4, 35.9, 32.1, 34.8)], "CZ": [(48.4, 51.2, 11.9, 19.0)],
    "DE": [(47.2, 55.1, 5.8, 15.1)], "DK": [(54.4, 57.9, 7.9, 15.3)], "EE": [(57.4, 59.9, 21.6, 28.4)],
    "ES": [(35.8, 43.9, -9.5, 4.5), (27.5, 29.6, -18.4, -13.2)], "FI": [(59.6, 70.2, 19.0, 31.7)],
    "FR": [(41.2, 51.2, -5.4, 9.8)], "GB": [(49.8, 60.9, -8.8, 2.0)], "GR": [(34.6, 41.9, 19.2, 28.4)],
    "HR": [(42.2, 46.6, 13.3, 19.6)], "HU": [(45.7, 48.7, 15.9, 23.0)], "IE": [(51.2, 55.5, -10.9, -5.8)],
    "IS": [(63.1, 66.7, -24.7, -13.3)], "IT": [(35.4, 47.2, 6.5, 18.7)], "LI": [(46.9, 47.3, 9.4, 9.7)],
    "LT": [(53.8, 56.5, 20.8, 26.9)], "LU": [(49.4, 50.2, 5.7, 6.6)], "LV": [(55.6, 58.1, 20.8, 28.3)],
    "MA": [(27.6, 36.0, -13.3, -0.9)], "MD": [(45.4, 48.5, 26.6, 30.2)], "ME": [(41.8, 43.6, 18.4, 20.4)],
    "MK": [(40.8, 42.4, 20.4, 23.1)], "MT": [(35.7, 36.2, 14.1, 14.6)], "NL": [(50.7, 53.6, 3.2, 7.3)],
    "NO": [(57.9, 71.3, 4.4, 31.2)], "PL": [(48.9, 54.9, 14.0, 24.2)],
    "PT": [(36.8, 42.2, -9.6, -6.1), (30.0, 39.8, -31.5, -16.1)], "RO": [(43.5, 48.3, 20.2, 29.8)],
    "RS": [(42.2, 46.2, 18.8, 23.1)], "SE": [(55.3, 69.1, 10.9, 24.2)], "SI": [(45.4, 46.9, 13.3, 16.7)],
    "SK": [(47.7, 49.7, 16.8, 22.6)], "TR": [(35.8, 42.2, 25.6, 44.9)], "UA": [(44.3, 52.4, 22.1, 40.3)],
    "XK": [(41.8, 43.3, 19.9, 21.9)],
}


def plausible(country: str, lat, lon) -> bool:
    """Czy współrzędne mogą należeć do kraju. Kraj spoza tabeli: wystarczy poprawny zakres i nie punkt (0, 0)."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or (lat == 0.0 and lon == 0.0) or lat != lat or lon != lon:
        return False
    boxes = COUNTRY_BOXES.get(str(country or "").strip().upper())
    return True if boxes is None else any(a <= lat <= b and c <= lon <= d for a, b, c, d in boxes)


def repair(country: str, lat, lon) -> Optional[tuple[float, float]]:
    """Poprawne współrzędne albo None. Zamienione miejscami lat/lon (częsty błąd ręcznego wpisu) są naprawiane."""
    if plausible(country, lat, lon):
        return float(lat), float(lon)
    if plausible(country, lon, lat):
        return float(lon), float(lat)
    return None


def norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


def default_path() -> Path:
    env = os.environ.get("LTL_POSTAL_DB")
    if env:
        return Path(env)
    db = os.environ.get("LTL_DB_PATH")
    return (Path(db).parent if db else Path(__file__).resolve().parent.parent / "data") / "postal_codes.db"


@dataclass
class Hit:
    lat: float
    lon: float
    place: str = ""
    approx: bool = False       # przybliżenie ze wspólnego początku kodu, a nie dokładne trafienie


class PostalDB:
    """Kod pocztowy -> współrzędne i miejscowość z lokalnego pliku SQLite (tylko do odczytu w aplikacji)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else default_path()
        self._mtime = None
        self._conn: Optional[sqlite3.Connection] = None

    def _db(self) -> Optional[sqlite3.Connection]:
        """Połączenie otwierane na nowo, gdy plik został podmieniony (aktualizacja bazy bez restartu aplikacji)."""
        try:
            m = self.path.stat().st_mtime
        except OSError:
            self.close()
            return None
        if self._conn is None or m != self._mtime:
            self.close()
            try:
                self._conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
                self._mtime = m
            except sqlite3.Error:
                self._conn = None
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
        self._conn, self._mtime = None, None

    def available(self) -> bool:
        return self._db() is not None

    def lookup(self, country: str, candidates: Iterable[str]) -> Optional[Hit]:
        """Dokładne trafienie kodu (kolejne warianty zapisu)."""
        db = self._db()
        if db is None:
            return None
        try:
            for cand in candidates:
                row = db.execute("SELECT lat, lon, place FROM postal WHERE country=? AND code_norm=?", (country, norm(cand))).fetchone()
                if row:
                    return Hit(row[0], row[1], row[2] or "")
        except sqlite3.Error:
            return None
        return None

    def nearest_prefix(self, country: str, code: str, min_len: int = 2) -> Optional[Hit]:
        """Przybliżenie: średnia z kodów o najdłuższym wspólnym początku (min. ``min_len`` znaków)."""
        db = self._db()
        if db is None:
            return None
        c = norm(code)
        try:
            for n in range(len(c) - 1, min_len - 1, -1):
                row = db.execute("SELECT AVG(lat), AVG(lon), COUNT(*) FROM postal WHERE country=? AND code_norm LIKE ?",
                                 (country, c[:n] + "%")).fetchone()
                if row and row[2]:
                    return Hit(row[0], row[1], "", approx=True)
        except sqlite3.Error:
            return None
        return None

    def stats(self) -> dict:
        """{'total': n, 'countries': {kraj: n}, 'built': data}"""
        db = self._db()
        if db is None:
            return {"total": 0, "countries": {}, "built": ""}
        try:
            by = dict(db.execute("SELECT country, COUNT(*) FROM postal GROUP BY country ORDER BY country").fetchall())
            built = (db.execute("SELECT value FROM meta WHERE key='built'").fetchone() or [""])[0]
        except sqlite3.Error:
            return {"total": 0, "countries": {}, "built": ""}
        return {"total": sum(by.values()), "countries": by, "built": built}


# --------------------------------------------------------------------------- budowa bazy (używa scripts/build_postal_db.py)
@dataclass
class Row:
    country: str
    code: str
    place: str
    lat: float
    lon: float


def parse_geonames(text: str, country: str = "") -> list[Row]:
    """Plik GeoNames (TSV): kraj, kod, miejscowość, 3x(nazwa, kod) administracyjne, lat, lon, dokładność."""
    rows = []
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) < 11 or not p[1].strip():
            continue
        try:
            lat, lon = float(p[9]), float(p[10])
        except ValueError:
            continue
        cc, code = (p[0] or country).strip().upper(), p[1].strip()
        if cc == "LU":                            # GeoNames zapisuje Luksemburg jako „L-1111”; aplikacja i kody kontrolne szukają „1111”
            code = re.sub(r"^L[\s\-]+", "", code.upper())
        rows.append(Row(cc, code, p[2].strip(), lat, lon))
    return rows


# kody kontrolne: miejscowości o znanych współrzędnych - baza musi je trafić z dokładnością do kilkudziesięciu km
CHECKPOINTS = [
    ("DE", "44135", "Dortmund", 51.51, 7.47), ("DE", "10115", "Berlin", 52.53, 13.38), ("DE", "20095", "Hamburg", 53.55, 9.99),
    ("PL", "00-001", "Warszawa", 52.23, 21.01), ("PL", "62-800", "Kalisz", 51.76, 18.09), ("FR", "75001", "Paryż", 48.86, 2.34),
    ("BE", "1000", "Bruksela", 50.85, 4.35), ("NL", "1011", "Amsterdam", 52.37, 4.90), ("LU", "1111", "Luksemburg", 49.61, 6.13),
    ("IT", "20121", "Mediolan", 45.47, 9.19), ("AT", "1010", "Wiedeń", 48.21, 16.37), ("CZ", "110 00", "Praga", 50.08, 14.43),
    ("CH", "8001", "Zurych", 47.37, 8.54), ("ES", "28001", "Madryt", 40.42, -3.69), ("GB", "SW1A", "Londyn", 51.50, -0.14),
    ("DK", "1050", "Kopenhaga", 55.68, 12.57), ("SK", "811 01", "Bratysława", 48.15, 17.11), ("HU", "1011", "Budapeszt", 47.50, 19.04),
]


def validate_rows(rows: list[Row], max_group_km: float = 350.0) -> tuple[list[Row], list[tuple[Row, str]]]:
    """(poprawne wiersze, odrzucone z powodem). Odrzucamy: punkt poza krajem oraz kod odległy o ponad ``max_group_km``
    od mediany kodów z tym samym początkiem (dwa pierwsze znaki) - to wyłapuje pomyłki w danych źródłowych."""
    good, bad = [], []
    for r in rows:
        if not plausible(r.country, r.lat, r.lon):
            bad.append((r, "współrzędne poza granicami kraju"))
        else:
            good.append(r)
    groups: dict[tuple[str, str], list[Row]] = {}
    for r in good:
        n = norm(r.code)
        if r.country in ("GB", "IE") or len(n) < 3 or not n[:2].isdigit():
            continue                                   # kody z literami (GB, IE) - kontrola prostokątem wystarczy
        groups.setdefault((r.country, n[:2]), []).append(r)
    out_of_line: set[int] = set()
    for members in groups.values():
        if len(members) < 5:
            continue
        mlat, mlon = statistics.median(m.lat for m in members), statistics.median(m.lon for m in members)
        for m in members:
            if float(haversine_km(m.lat, m.lon, mlat, mlon)) > max_group_km:
                out_of_line.add(id(m))
                bad.append((m, f"odległy o ponad {max_group_km:.0f} km od pozostałych kodów z początkiem {norm(m.code)[:2]}"))
    return [r for r in good if id(r) not in out_of_line], bad


def check_points(db_path: Path, tolerance_km: float = 40.0, prefix_tolerance_km: float = 60.0) -> list[str]:
    """Kontrola punktów kontrolnych: lista opisów kodów, które baza zna za daleko od właściwego miejsca (albo wcale).
    Gdy samego kodu kontrolnego nie ma w danych GeoNames (np. PL 00-001, LU 1111 - zdarza się, że zbiór go nie zawiera), sprawdzamy średnią sąsiednich kodów z tym
    samym początkiem (``nearest_prefix``, luźniejsza tolerancja): brak kodu to nie błąd danych, błędem jest dopiero brak jakichkolwiek kodów z tym początkiem
    albo współrzędne daleko od miasta."""
    from .geo import postal_candidates                         # import tutaj: geo importuje ten moduł
    db, problems = PostalDB(db_path), []
    for country, code, city, lat, lon in CHECKPOINTS:
        hit, tol, label = db.lookup(country, postal_candidates(country, code)), tolerance_km, ""
        if hit is None:
            hit, tol, label = db.nearest_prefix(country, code), prefix_tolerance_km, " (średnia sąsiednich kodów, bo samego kodu nie ma w danych)"
        if hit is None:
            problems.append(f"{country} {code} ({city}): brak w bazie")
        elif float(haversine_km(hit.lat, hit.lon, lat, lon)) > tol:
            problems.append(f"{country} {code} ({city}): baza ma {hit.lat:.3f}, {hit.lon:.3f}{label} - za daleko od {lat}, {lon}")
    db.close()
    return problems


def write_db(path: Path, rows: list[Row], built: str) -> int:
    """Zapisuje bazę (atomowo: najpierw plik tymczasowy). Wiele wpisów tego samego kodu (różne miejscowości) = ich średnia
    (a gdy rozrzut przekracza 30 km - mediana, żeby jedna błędna pozycja nie przesuwała kodu)."""
    by: dict[tuple[str, str], list[Row]] = {}
    for r in rows:
        by.setdefault((r.country, norm(r.code)), []).append(r)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.execute("CREATE TABLE postal (country TEXT NOT NULL, code_norm TEXT NOT NULL, code TEXT NOT NULL, place TEXT, "
                    "lat REAL NOT NULL, lon REAL NOT NULL, PRIMARY KEY (country, code_norm)) WITHOUT ROWID")
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        out = []
        for (country, n), members in by.items():
            lat, lon = statistics.mean(m.lat for m in members), statistics.mean(m.lon for m in members)
            if any(float(haversine_km(m.lat, m.lon, lat, lon)) > 30.0 for m in members):
                lat, lon = statistics.median(m.lat for m in members), statistics.median(m.lon for m in members)
            out.append((country, n, members[0].code, members[0].place, round(lat, 5), round(lon, 5)))
        con.executemany("INSERT INTO postal VALUES (?,?,?,?,?,?)", out)
        con.execute("INSERT INTO meta VALUES ('built', ?)", (built,))
        con.commit()
    finally:
        con.close()
    os.replace(tmp, path)
    return len(out)
