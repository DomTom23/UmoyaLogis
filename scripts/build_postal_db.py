"""Buduje lokalną bazę kodów pocztowych z współrzędnymi (GeoNames) dla krajów, z których map korzystamy.

Użycie (na serwerze, w kontenerze):
    docker compose exec -T app python scripts/build_postal_db.py
    python scripts/build_postal_db.py --countries PL DE FR --out data/postal_codes.db
    python scripts/build_postal_db.py --from-dir katalog_z_plikami_GeoNames   # bez internetu: pliki PL.txt / PL.zip itd.

Dane: https://download.geonames.org/export/zip/<KRAJ>.zip (licencja CC-BY 4.0, autor: GeoNames). Każdy kod jest sprawdzany:
współrzędne muszą leżeć w kraju, a kod nie może być odległy o ponad 350 km od pozostałych kodów z tym samym początkiem.
Odrzucone wpisy trafiają do ``postal_codes_rejected.csv`` obok bazy. Na końcu skrypt sprawdza kody kontrolne (Dortmund, Berlin,
Warszawa…); gdy któryś jest za daleko od właściwego miejsca, kończy się błędem i NIE podmienia dotychczasowej bazy.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ltl import postal  # noqa: E402

# kraje z map Valhalli (DEPLOY.md) - ta sama lista co w deploy/download_maps.ps1
DEFAULT_COUNTRIES = ["PL", "DE", "FR", "BE", "NL", "LU", "IT", "AT", "CZ", "CH", "ES", "GB", "DK", "SK", "HU"]
URL = "https://download.geonames.org/export/zip/{cc}.zip"


def fetch(cc: str, retries: int = 3) -> str:
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(URL.format(cc=cc), headers={"User-Agent": "UmoyaLogis-LTL/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = resp.read()
            return read_zip(io.BytesIO(data), cc)
        except (urllib.error.URLError, OSError, zipfile.BadZipFile) as e:
            last = e
            time.sleep(2 * attempt)
    raise RuntimeError(f"{cc}: nie udało się pobrać danych GeoNames ({last})")


def read_zip(fh, cc: str) -> str:
    with zipfile.ZipFile(fh) as z:
        return z.read(f"{cc}.txt").decode("utf-8")


def from_dir(folder: Path, cc: str) -> str:
    txt, zp = folder / f"{cc}.txt", folder / f"{cc}.zip"
    if txt.exists():
        return txt.read_text(encoding="utf-8")
    if zp.exists():
        with zp.open("rb") as fh:
            return read_zip(fh, cc)
    raise FileNotFoundError(f"brak {txt} ani {zp}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--countries", nargs="+", default=DEFAULT_COUNTRIES, help="kody krajów (domyślnie kraje z map)")
    ap.add_argument("--out", type=Path, default=None, help="plik bazy (domyślnie obok LTL_DB_PATH: postal_codes.db)")
    ap.add_argument("--from-dir", type=Path, default=None, help="katalog z już pobranymi plikami GeoNames (tryb bez internetu)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    out = a.out or postal.default_path()
    say = (lambda *x: None) if a.quiet else print

    rows, failed = [], []
    for cc in a.countries:
        cc = cc.upper()
        try:
            text = from_dir(a.from_dir, cc) if a.from_dir else fetch(cc)
        except (RuntimeError, OSError) as e:
            failed.append(cc)
            print(f"BŁĄD {e}", file=sys.stderr)
            continue
        part = postal.parse_geonames(text, cc)
        say(f"{cc}: {len(part)} wpisów")
        rows += part
    if failed:
        print(f"Przerwano: brak danych dla {', '.join(failed)} - dotychczasowa baza nie została zmieniona.", file=sys.stderr)
        return 2

    good, bad = postal.validate_rows(rows)
    rejected = out.with_name("postal_codes_rejected.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with rejected.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["kraj", "kod", "miejscowosc", "lat", "lon", "powod"])
        for r, why in bad:
            w.writerow([r.country, r.code, r.place, r.lat, r.lon, why])
    # budowa do pliku tymczasowego, kontrola, dopiero potem podmiana
    candidate = out.with_name(out.name + ".new")
    n = postal.write_db(candidate, good, datetime.now().strftime("%Y-%m-%d %H:%M"))
    problems = postal.check_points(candidate)
    if problems:
        candidate.unlink(missing_ok=True)
        print("Kontrola punktów kontrolnych NIE przeszła - dotychczasowa baza nie została zmieniona:", file=sys.stderr)
        for p in problems:
            print("  - " + p, file=sys.stderr)
        return 3
    candidate.replace(out)
    say(f"Zapisano {n} kodów w {out}; odrzucono {len(bad)} (lista: {rejected}). Kontrola punktów kontrolnych: OK.")
    say("Dane: GeoNames (CC-BY 4.0), https://www.geonames.org/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
