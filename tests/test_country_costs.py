"""Myto i paliwo wg kraju: siatka krajów, podział kilometrów trasy, model kosztów, ustawienie wspólne i arkusz trasy."""
import pytest

pytest.importorskip("fastapi")

from ltl import costs  # noqa: E402
from ltl.countries import UNKNOWN, country_at, shape_km_by_country  # noqa: E402
from ltl.runtime import cost_params, country_rates  # noqa: E402
from ltl.settings import COUNTRY_KEY, clean_countries, defaults, sanitize  # noqa: E402
from tests.test_api import client  # noqa: E402,F401  (fixture ``client``: auto WX 1 z trasą Berlin -> Paryż)


def test_country_grid_knows_cities_and_border_pairs():
    known = {"DE": [(52.52, 13.40), (48.57, 7.81)], "PL": [(52.23, 21.01), (52.35, 14.56)], "FR": [(48.86, 2.35), (48.58, 7.75)], "CZ": [(50.08, 14.43)],
             "AT": [(48.21, 16.37)], "IT": [(45.44, 12.32)], "ES": [(40.42, -3.70)], "GB": [(52.11, -2.33), (51.13, 1.31)], "CH": [(47.37, 8.54)], "LU": [(49.61, 6.13)]}
    for cc, pts in known.items():
        for lat, lon in pts:
            assert country_at(lat, lon) == cc, (cc, lat, lon)                 # także po obu stronach granicy (Słubice / Kehl)
    assert country_at(-33.9, 151.2) == UNKNOWN                               # poza siatką Europy


def test_shape_km_is_split_by_country_and_sums_to_the_server_km():
    split = shape_km_by_country([(52.52, 13.40), (48.86, 2.35)], 1050.0)      # Berlin -> Paryż prostą: DE, BE/LU, FR
    assert sum(split.values()) == pytest.approx(1050.0) and {"DE", "FR"} <= set(split) and split["DE"] > split["FR"] > 100
    long_straight = shape_km_by_country([(52.0, 14.0), (52.0, 24.0)], 700.0)  # długi prosty odcinek jest próbkowany (nie dostaje jednego kraju)
    assert set(long_straight) >= {"DE", "PL"}
    assert shape_km_by_country([], 100.0) == {UNKNOWN: 100.0} and shape_km_by_country([(1, 1), (2, 2)], 0) == {}


def test_costs_use_country_rates_and_stay_flat_without_them():
    flat = costs.CostParams(toll_eur_per_km=0.20, fuel_price_eur=1.70)
    split = {"DE": 600.0, "FR": 400.0}
    base = costs.operating_cost(1000.0, 2, flat)
    assert costs.operating_cost(1000.0, 2, flat, km_by_country=split)["tolls"] == base["tolls"]       # bez tabeli krajów: wynik jak dotąd
    assert [r["cc"] for r in costs.operating_cost(1000.0, 2, flat, km_by_country=split)["by_country"]] == ["DE", "FR"]
    p = costs.CostParams(toll_eur_per_km=0.20, fuel_price_eur=1.70, toll_by_country={"DE": 0.35}, fuel_by_country={"FR": 2.0})
    c = costs.operating_cost(1000.0, 2, p, km_by_country=split)
    assert c["tolls"] == pytest.approx(600 * 0.35 + 400 * 0.20)                                          # DE własna stawka, FR ogólna
    assert c["fuel"] == pytest.approx(600 * 0.27 * 1.70 + 400 * 0.27 * 2.0)                              # 27 l/100 km
    assert c["total"] == pytest.approx(c["labor"] + c["fuel"] + c["tolls"])
    scaled = costs.operating_cost(800.0, 2, p, km_by_country={"DE": 600.0, "FR": 400.0})                # km krajów skalowane do dystansu trasy
    assert sum(r["km"] for r in scaled["by_country"]) == pytest.approx(800.0)
    no_split = costs.operating_cost(1000.0, 2, p)                                                        # brak kilometrów w krajach: stawka ogólna
    assert no_split["tolls"] == base["tolls"] and "by_country" not in no_split


def test_country_table_is_sanitized_and_becomes_cost_params():
    rows = clean_countries([{"cc": " de ", "toll": 0.35, "fuel": 1.6}, {"cc": "DE", "toll": 9}, {"cc": "FRA"}, {"cc": "fr", "toll": 5, "fuel": 0.1},
                            {"cc": "pl", "toll": "x", "fuel": None}, "zly", {"cc": "CZ", "toll": float("nan")}])
    assert rows == [{"cc": "DE", "toll": 0.35, "fuel": 1.6}, {"cc": "FR", "toll": 2.0, "fuel": 0.5}, {"cc": "PL", "toll": None, "fuel": None}, {"cc": "CZ", "toll": None, "fuel": None}]
    assert clean_countries("nie lista") == [] and len(clean_countries([{"cc": f"A{chr(65 + i)}"} for i in range(26)] * 3)) == 26
    s = sanitize({COUNTRY_KEY: rows})
    toll, fuel = country_rates(s[COUNTRY_KEY])
    assert toll == {"DE": 0.35, "FR": 2.0} and fuel == {"DE": 1.6, "FR": 0.5}
    assert cost_params(s).toll_by_country == toll and sanitize({})[COUNTRY_KEY] == [] and COUNTRY_KEY not in defaults()


def test_country_rates_change_route_costs_and_show_the_breakdown(client):
    c, store, vid = client
    flat = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    by = {r["cc"]: r for r in flat["by_country"]}
    assert {"DE", "FR"} <= set(by) and sum(r["km"] for r in by.values()) == pytest.approx(flat["route_info"]["km"], rel=0.02)
    assert sum(r["toll"] for r in by.values()) == pytest.approx(flat["cost"]["tolls"], abs=0.2)           # bez tabeli: myto ogólne rozbite na kraje
    r = c.put("/api/sim/settings", json={"values": {COUNTRY_KEY: [{"cc": "de", "toll": 0.40, "fuel": 1.50}, {"cc": "FR", "toll": 0.10, "fuel": None}]}})
    assert r.status_code == 200 and r.json()["values"][COUNTRY_KEY] == [{"cc": "DE", "toll": 0.4, "fuel": 1.5}, {"cc": "FR", "toll": 0.1, "fuel": None}]
    after = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]                           # zmiana tabeli unieważnia arkusze (klucz pamięci)
    de, fr = [{x["cc"]: x for x in after["by_country"]}[k] for k in ("DE", "FR")]
    assert de["toll"] == pytest.approx(de["km"] * 0.40, abs=0.1) and fr["toll"] == pytest.approx(fr["km"] * 0.10, abs=0.1)
    assert de["fuel"] == pytest.approx(de["km"] * 0.27 * 1.50, abs=0.1)
    assert after["cost"]["tolls"] != flat["cost"]["tolls"] and after["cost"]["total"] == pytest.approx(
        after["cost"]["labor"] + after["cost"]["fuel"] + after["cost"]["tolls"] + (after["cost"]["fees"] or 0) + (after["cost"]["idle_cost"] or 0), abs=0.1)
    assert after["assumptions"]["countries"][0]["cc"] == "DE"
    assert c.get("/api/sim/settings").json()["values"][COUNTRY_KEY][0]["cc"] == "DE"                      # ustawienie wspólne: widać je przy odczycie
    c.put("/api/sim/settings", json={"values": {"s_fuel": 1.8}})                                          # zmiana innego ustawienia nie kasuje tabeli
    assert len(c.get("/api/sim/settings").json()["values"][COUNTRY_KEY]) == 2
    c.put("/api/sim/settings", json={"values": {COUNTRY_KEY: []}})
    assert c.get("/api/sim/settings").json()["values"][COUNTRY_KEY] == []


def test_finished_route_keeps_the_country_breakdown_and_rates_in_the_archive(client):
    c, store, vid = client
    c.put("/api/sim/settings", json={"values": {COUNTRY_KEY: [{"cc": "DE", "toll": 0.40, "fuel": None}]}})
    rid = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]["route_id"]
    assert c.post(f"/api/routes/{rid}/status", json={"status": "done"}).status_code == 200
    c.put("/api/sim/settings", json={"values": {COUNTRY_KEY: [{"cc": "DE", "toll": 0.01, "fuel": None}]}})   # późniejsza zmiana stawek nie rusza historii
    done = c.get(f"/api/vehicles/{vid}/done?scope=group").json()["routes"][0]
    assert {x["cc"] for x in done["by_country"]} >= {"DE", "FR"} and done["assumptions"]["countries"][0]["toll"] == 0.4
    arc = c.get("/api/archive").json()["routes"][0]
    assert arc["assumptions"]["countries"][0]["toll"] == 0.4
    rows = store.archive_countries([rid])
    assert {r["cc"] for r in rows} >= {"DE", "FR"} and all(r["route_id"] == rid for r in rows)
    assert sum(r["tolls_eur"] for r in rows) == pytest.approx(arc["tolls_eur"], abs=0.2)
