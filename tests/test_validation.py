"""Kontrola danych wejściowych: wartości niemożliwe są odrzucane z komunikatem (400), nic się po nich nie zapisuje."""
import pytest

from ltl import validate
from ltl.ownpoints import build_owned_orders
from tests.test_api import client  # noqa: F401  (ta sama baza testowa co w testach API)

BASE = {"client": "X", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
        "price_eur": 500.0, "ldm": 2.0, "weight_t": 2.0, "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3}


def test_numbers_and_dates_are_read_strictly():
    assert validate.number("1 500,50", "Fracht") == 1500.5 and validate.number("1.500,50", "Fracht") == 1500.5
    assert validate.number("", "Fracht") is None and validate.number(0, "Fracht") == 0
    for bad in (-1, "abc", "12zł", float("inf"), True, "-5"):
        with pytest.raises(ValueError):
            validate.number(bad, "Fracht")
    assert validate.day("05.01.2027") == "2027-01-05" and validate.day("2027-01-05") == "2027-01-05"
    for bad in ("01/02/2026", "jutro", "31.02.2026", "2206-12-20"):
        with pytest.raises(ValueError):
            validate.day(bad)


def _first(c, vid):
    return c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]


@pytest.mark.parametrize("change", [
    {"price_eur": -500}, {"ldm": -5}, {"weight_t": -3}, {"ldm": "dwa"}, {"price_eur": 1e12}, {"load_date": "2206-12-20"},
    {"load_date": "31.02.2026"}, {"start_country": "DEU"}, {"start_postal": "ąśż!!"}, {"distance_km": -10},
    {"load_date": "2026-12-20", "unload_date": "2026-12-10"}])
def test_manual_order_with_impossible_values_is_rejected(client, change):  # noqa: F811
    c, _, vid = client
    route = _first(c, vid)
    r = c.post(f"/api/variants/{route['variant_id']}/orders", json={"version": route["version"], "manual": [{**BASE, **change}]})
    assert r.status_code == 400 and r.json()["code"] == "invalid" and r.json()["message"], r.text
    assert _first(c, vid)["version"] == route["version"] and len(_first(c, vid)["children"]) == 2      # nic się nie zapisało


def test_edits_vehicle_start_date_and_paid_sections_are_validated(client):  # noqa: F811
    c, _, vid = client
    route = _first(c, vid)
    var, ver = route["variant_id"], route["version"]
    edit = lambda **f: c.patch(f"/api/variants/{var}/orders", json={"version": ver, "edits": [{"order_id": "T0", **f}]})
    for bad in ({"price_eur": -1}, {"price_eur": "abc"}, {"extra_pay_eur": -5}, {"pay_term_days": -5}, {"pay_status": "może"}):
        assert edit(**bad).status_code == 400, bad
    data = lambda **f: c.patch(f"/api/variants/{var}/orders/T0/data", json={"version": ver, "fields": f})
    for bad in ({"ldm": -3}, {"weight_t": "osiem"}, {"load_date": "01/02/2026"}, {"distance_km": -1}, {"price_eur": -1}):
        assert data(**bad).status_code == 400, bad
    assert c.post("/api/vehicles", json={"name": "A", "max_ldm": -1}).status_code == 400
    assert c.post("/api/vehicles", json={"name": "A", "max_weight_t": 0}).status_code == 400
    assert c.post("/api/vehicles", json={"name": "A", "start_country": "POL"}).status_code == 400
    assert c.put(f"/api/variants/{var}/settings", json={"version": ver, "start_at": "kiedyś"}).status_code == 400
    assert c.put(f"/api/variants/{var}/paid-sections", json={"version": ver, "sections": [{"name": "Prom", "cost_eur": -9}]}).status_code == 400
    assert _first(c, vid)["version"] == ver                                                     # żadna z błędnych zmian nie weszła


def test_reversed_dates_in_a_saved_order_only_warn(client):  # noqa: F811
    c, _, vid = client
    route = _first(c, vid)
    var, ver = route["variant_id"], route["version"]
    r = c.patch(f"/api/variants/{var}/orders/T0/data", json={"version": ver, "fields": {"unload_date": "2026-11-20"}})   # poprawianie po jednej dacie jest możliwe
    assert r.status_code == 200
    assert any("przed datą załadunku" in p for p in _first(c, vid)["problems"])


def test_unreadable_saved_start_date_does_not_block_the_list(client):  # noqa: F811
    c, store, vid = client
    route = _first(c, vid)
    row = store.get_variant(route["variant_id"])
    plan = {**row["data"], "start_at": "kiedyś"}
    store.save_variant(route["variant_id"], plan, row["version"], "dawne API")
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=group").status_code == 200


def test_owned_orders_with_bad_values_are_reported_not_silently_changed():
    geo = lambda c, p: (52.0, 13.0, "baza")
    row = {"client": "x", "country": "DE", "postal": "20095", "drop_country": "FR", "drop_postal": "75001"}
    df, notes = build_owned_orders([{**row, "ldm": -3, "weight": -2}], geo)
    assert df.empty and any("LDM" in n for n in notes)                                          # dawniej: po cichu cała naczepa
    df, notes = build_owned_orders([{**row, "ldm": 2, "date": "abc"}], geo)
    assert len(df) == 1 and any("abc" in n for n in notes)


def test_unknown_postal_code_is_reported_and_can_be_located_by_hand(client, monkeypatch, tmp_path):  # noqa: F811
    from api import app as api_app
    from ltl import ws_service
    from ltl.geo import COUNTRY_CENTROIDS, Geocoder
    shared = {online: Geocoder(online=False, cache_path=tmp_path / "geo.json") for online in (True, False)}
    monkeypatch.setattr(ws_service, "_GEOCODERS", shared)
    c, store, vid = client
    svc = api_app.service()
    fake_ctx = svc.ctx

    def ctx(fmt):                                        # trasy z atrapy, ale kody pocztowe z prawdziwego geokodera (bez internetu)
        out = fake_ctx(fmt)
        out.geocode = lambda country, postal: shared[False].locate(country, postal)[:2]
        return out
    svc.ctx = ctx
    route = _first(c, vid)
    manual = {k: v for k, v in BASE.items() if not k.endswith(("_lat", "_lon"))}
    manual["end_postal"] = "00000"
    r = c.post(f"/api/variants/{route['variant_id']}/orders", json={"version": route["version"], "manual": [manual]})
    assert r.status_code == 200 and any("Nie znaleziono kodu FR 00000" in p for p in r.json()["problems"])
    sheet = _first(c, vid)
    assert {"country": "FR", "postal": "00000"} in sheet["unlocated"] and any("00000" in p for p in sheet["problems"])
    r = c.post("/api/sim/geo/manual", json={"codes": [{"country": "FR", "postal": "00000", "lat": 45.76, "lon": 4.84}]})
    assert r.json() == {"saved": 1, "errors": []}
    assert c.post(f"/api/variants/{route['variant_id']}/recalc").status_code == 200
    sheet = _first(c, vid)
    assert not any(u["postal"] == "00000" for u in sheet["unlocated"])                          # punkt liczony z wpisanych współrzędnych
    stops = c.get(f"/api/variants/{route['variant_id']}/map").json()["stops"]
    assert any(abs(s["lat"] - 45.76) < 1e-6 for s in stops) and COUNTRY_CENTROIDS["FR"][0] != 45.76


def test_history_export_saved_again_by_polish_excel_keeps_dates_and_prices():
    from datetime import date

    from ltl import ingest
    head = "client;start_country;start_postal;end_country;end_postal;load_date;unload_date;weight_t;ldm;price_eur;load_from\n"
    rows = ("ACME;DE;20095;FR;75001;05.01.2027;13.01.2027;2,5;2;1.500,00;05.01.2027 08:00\n"
            "ACME2;DE;20095;FR;75001;2027-01-05;2027-01-13;2.5;2;1 500;2027-01-05T08:00:00\n")
    df = ingest.structured_orders("h.csv", (head + rows).encode("cp1250"))
    assert list(df["load_date"]) == [date(2027, 1, 5)] * 2 and list(df["unload_date"]) == [date(2027, 1, 13)] * 2      # nie 1 maja
    assert list(df["price_eur"]) == [1500.0, 1500.0] and list(df["weight_t"]) == [2.5, 2.5]
    assert all(str(x).startswith("2027-01-05 08:00") for x in df["load_from"])


def test_warnings_about_data_do_not_hide_load_suggestions(client):  # noqa: F811
    """Ostrzeżenie (nieznany kod, rozładunek przed załadunkiem) w trasie nie może wyciąć wszystkich propozycji „Znajdź doładunek”."""
    import pandas as pd

    from api import app as api_app
    from ltl.geo import COUNTRY_CENTROIDS
    c, store, vid = client
    svc = api_app.service()
    fake_ctx = svc.ctx

    def ctx(fmt):
        out = fake_ctx(fmt)
        out.geocode = lambda country, postal: COUNTRY_CENTROIDS["PL"] if country == "PL" else (52.5, 13.4)     # start auta: kod nieznany
        return out
    svc.ctx = ctx
    store.save_pool("Domyślny", pd.DataFrame([{"id": "D1", "client": "K", "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001",
                                              "start_lat": 52.5, "start_lon": 13.4, "end_lat": 48.86, "end_lon": 2.35, "ldm": 2.0, "weight_t": 3.0,
                                              "load_date": "2026-12-01", "unload_date": "2026-12-03", "price_eur": 900.0, "price_used_eur": 900.0}]))
    route = _first(c, vid)
    assert any("Nie znaleziono kodu PL" in p for p in route["problems"])
    got = c.get(f"/api/variants/{route['variant_id']}/suggest").json()
    assert [x["id"] for x in got["candidates"]] == ["D1"], got
