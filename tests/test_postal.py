"""Lokalna baza kodów pocztowych i kontrola współrzędnych (Dortmund na Antarktydzie nie może się już zdarzyć)."""
import json
import sys
from pathlib import Path

import pytest

from ltl import postal
from ltl.geo import Geocoder

ROOT = Path(__file__).resolve().parent.parent


def geonames_line(cc, code, place, lat, lon):
    return "\t".join([cc, code, place, "Land", "NW", "", "", "", "", str(lat), str(lon), "4"])


def fixture_text(cc: str) -> str:
    """Plik w formacie GeoNames z kodami kontrolnymi tego kraju + celowymi błędami (Niemcy)."""
    lines = [geonames_line(c, code, city, lat, lon) for c, code, city, lat, lon in postal.CHECKPOINTS if c == cc]
    if cc == "DE":
        lines += [geonames_line("DE", f"4413{i}", "Dortmund", 51.5 + i * 0.01, 7.4 + i * 0.01) for i in range(6)]
        lines += [geonames_line("DE", "44999", "Błąd", -78.2, 7.5),                      # Antarktyda
                  geonames_line("DE", "44998", "Błąd2", 48.1, 11.6)]                    # Monachium w grupie kodów 44 (Dortmund)
        lines += [geonames_line("DE", "44135", "Dortmund Mitte", 51.52, 7.46)]          # drugi wpis tego samego kodu
    return "\n".join(lines) + "\n"


def test_plausible_and_repair_catch_antarctica_swapped_and_zero():
    assert postal.plausible("DE", 51.51, 7.47)
    assert not postal.plausible("DE", -78.2, 7.5)                  # Antarktyda
    assert not postal.plausible("DE", 0, 0) and not postal.plausible("PL", None, 19)
    assert not postal.plausible("PL", 52.2, 121.0)
    assert postal.repair("DE", 7.47, 51.51) == (51.51, 7.47)       # zamienione lat/lon naprawiamy
    assert postal.repair("DE", -78.2, 7.5) is None
    assert postal.plausible("XX", 10, 10) and not postal.plausible("XX", 0, 0)    # kraj spoza tabeli: tylko zakres
    assert postal.plausible("ES", 28.1, -15.4)                      # Wyspy Kanaryjskie


def test_parse_validate_write_and_lookup(tmp_path):
    rows = postal.parse_geonames(fixture_text("DE"))
    good, bad = postal.validate_rows(rows)
    reasons = {r.code: why for r, why in bad}
    assert "poza granicami" in reasons["44999"] and "odległy" in reasons["44998"] and len(bad) == 2
    path = tmp_path / "p.db"
    n = postal.write_db(path, good, "2026-12-03")
    db = postal.PostalDB(path)
    hit = db.lookup("DE", ["44135"])
    assert hit and abs(hit.lat - 51.515) < 0.02 and abs(hit.lon - 7.465) < 0.02            # średnia dwóch wpisów kodu
    assert db.lookup("DE", ["99999"]) is None
    near = db.nearest_prefix("DE", "44137")
    assert near and near.approx and abs(near.lat - 51.5) < 0.3
    st = db.stats()
    assert st["total"] == n and st["countries"]["DE"] == n and st["built"] == "2026-12-03"
    assert postal.check_points(path) == [f"{c} {code} ({city}): brak w bazie" for c, code, city, _, _ in postal.CHECKPOINTS if c != "DE"]


def test_geocoder_uses_local_db_first_even_offline_and_ignores_bad_cache(tmp_path):
    path = tmp_path / "p.db"
    postal.write_db(path, postal.validate_rows(postal.parse_geonames(fixture_text("DE")))[0], "x")
    cache = tmp_path / "geo.json"
    cache.write_text(json.dumps({"DE|44135": [-78.2, 7.5], "DE|10115": [13.38, 52.53], "PL|00001": [0, 0],
                                 "DE|20095": [53.5, 9.9]}))                                    # Antarktyda, zamienione, zero, dobry
    g = Geocoder(online=False, cache_path=cache, postal_db=postal.PostalDB(path))
    assert g.cache_report == {"dropped": 2, "fixed": 1}                                       # PL 0,0 i Dortmund-Antarktyda usunięte
    lat, lon, src = g.locate("DE", "44135")
    assert src == "baza" and 51.4 < lat < 51.6 and 7.3 < lon < 7.6                             # Dortmund z bazy, nie z cache'u
    assert g.locate("DE", "10115")[2] == "baza"
    assert g.locate("DE", "20095")[2] == "baza"                                                # baza przed cache'em
    assert g._cache["DE|10115"][:2] == [52.53, 13.38]                                         # naprawione zamienione lat/lon
    assert g.locate("DE", "44137")[2] == "prefiks"                                             # nieznany kod: średnia z sąsiednich
    assert g.place_cached("DE", "44135").startswith("Dortmund")


def test_manual_coordinates_are_validated_and_win_over_everything(tmp_path):
    g = Geocoder(online=False, cache_path=tmp_path / "g.json", postal_db=postal.PostalDB(tmp_path / "brak.db"))
    with pytest.raises(ValueError, match="poza krajem"):
        g.set_manual("DE", "44135", -78.2, 7.5)
    g.set_manual("DE", "44135", 7.47, 51.51)                         # zamienione miejscami - naprawiamy
    assert g.locate("DE", "44135")[:2] == (51.51, 7.47)
    path = tmp_path / "p.db"
    postal.write_db(path, postal.parse_geonames(fixture_text("DE")), "x")
    g2 = Geocoder(online=False, cache_path=tmp_path / "g.json", postal_db=postal.PostalDB(path))
    assert g2.locate("DE", "44135") == (51.51, 7.47, "cache")        # ręczny wpis przed bazą


def test_online_results_outside_the_country_are_rejected(tmp_path, monkeypatch):
    import io
    import urllib.request

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    bad = json.dumps({"places": [{"latitude": "-78.2", "longitude": "7.5", "place name": "X"}]}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: R(bad))
    g = Geocoder(online=True, cache_path=None, postal_db=postal.PostalDB(tmp_path / "brak.db"))
    assert g._fetch("DE", "44135") is None                           # nie trafia do cache'u ani na mapę


def test_build_script_end_to_end_and_refuses_to_replace_db_when_checkpoints_fail(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_postal_db as b
    src = tmp_path / "src"
    src.mkdir()
    for cc in b.DEFAULT_COUNTRIES:
        (src / f"{cc}.txt").write_text(fixture_text(cc), encoding="utf-8")
    out = tmp_path / "out" / "postal_codes.db"
    assert b.main(["--from-dir", str(src), "--out", str(out), "--quiet"]) == 0
    assert postal.PostalDB(out).lookup("DE", ["44135"]) is not None
    rej = (out.parent / "postal_codes_rejected.csv").read_text(encoding="utf-8")
    assert "44999" in rej and "44998" in rej                        # lista odrzuconych wpisów
    before = out.read_bytes()
    (src / "DE.txt").write_text(geonames_line("DE", "44135", "Dortmund", 48.0, 11.5) * 1 + "\n", encoding="utf-8")   # Dortmund w Monachium
    assert b.main(["--from-dir", str(src), "--out", str(out), "--quiet"]) == 3                                     # kontrola nie przeszła
    assert out.read_bytes() == before                                                                              # stara baza nietknięta
    (src / "FR.txt").unlink()
    (src / "FR.zip").unlink(missing_ok=True)
    assert b.main(["--from-dir", str(src), "--out", str(out), "--quiet"]) == 2                                     # brak danych kraju


def test_checkpoint_missing_in_the_dump_passes_through_neighbouring_codes_but_wrong_neighbours_fail(tmp_path):
    """GeoNames nie ma kodu kontrolnego (np. PL 00-001, LU 1111), ale ma sąsiednie z tym samym początkiem: kontrola przechodzi; sąsiednie kody daleko od miasta - nie."""
    rows = [postal.Row("PL", "00-002", "Warszawa", 52.24, 21.0), postal.Row("PL", "00-003", "Warszawa", 52.25, 21.01), postal.Row("LU", "1110", "Luxembourg", 49.61, 6.13)]
    path = tmp_path / "p.db"
    postal.write_db(path, rows, "x")
    problems = postal.check_points(path)
    assert not any(p.startswith(("PL 00-001", "LU 1111")) for p in problems)                  # kodu kontrolnego brak, sąsiedzi dobrzy
    far = [postal.Row("PL", "00-002", "Warszawa", 50.06, 19.94), postal.Row("LU", "1110", "Luxembourg", 49.61, 6.13)]            # „Warszawa” w Krakowie
    postal.write_db(path, far, "x")
    assert any(p.startswith("PL 00-001") and "za daleko" in p for p in postal.check_points(path))


def test_luxembourg_codes_lose_the_country_prefix(tmp_path):
    """GeoNames podaje „L-1111”: bez obcięcia kod kontrolny LU 1111 „nie istniał w bazie” i cała budowa bazy kodów kończyła się błędem."""
    line = "\t".join(["LU", "L-1111", "Luxembourg", "", "", "", "", "", "", "49.61", "6.13", "6"])
    rows = postal.parse_geonames(line)
    assert [r.code for r in rows] == ["1111"]
    postal.write_db(tmp_path / "p.db", postal.validate_rows(rows)[0], "x")
    assert postal.PostalDB(tmp_path / "p.db").lookup("LU", ["1111"])
    assert not [e for e in postal.check_points(tmp_path / "p.db") if e.startswith("LU ")]
