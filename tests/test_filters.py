"""Filtry wykluczające i odczyt wymagań z opisu oferty (``ltl/needs.py``, ``eligibility``, ``quality``, ``pipeline``): przypadki z prawdziwych ofert (bez danych firm)."""
from datetime import date

import pandas as pd
import pytest

from ltl import needs
from ltl.cargo import CargoRules, apply_cargo_rules, effective_ldm
from ltl.costs import CostParams
from ltl.duplicates import DupParams
from ltl.eligibility import FleetProfile, check_eligibility
from ltl.ingest import clean_edited
from ltl.offer_text import extra_stops_mention
from ltl.parsers import find_dates, parse_orders, part_load_type
from ltl.pipeline import analyze_orders
from ltl.pricing import DEFAULT_RULES
from ltl.quality import flag_expired, km_issue, order_needs
from test_cargo_rules import Geo, _frame


def _why(desc="", fleet=FleetProfile(), **row) -> str:
    return check_eligibility(_frame([{"description": desc, **row}]), fleet)[0]


# ------------------------------------------------------------------ wymagania z opisu
@pytest.mark.parametrize("text,state", [("ADR un3480", True), ("26 Palet ADR UN3082, ZOLL STOP", True), ("UN-0431", True), ("No ADR No change", False), ("no ADR / no change", False),
                                        ("bez ADR", False), ("ADR: nie", False), ("non-ADR goods", False), ("Bez wymiany, ADR", True), ("bez wymiany palet", None), ("", None)])
def test_adr_is_read_from_the_description_and_a_denial_wins(text, state):
    assert needs.adr_state(text) is state
    assert (_why(text) == "ADR") is (state is True)
    assert _why(text, FleetProfile(adr=True)) == ""


def test_no_adr_in_the_description_removes_the_flag_but_the_marked_field_alone_stays():
    assert _why("No ADR No change", extras="monitoring, ADR") == ""        # dodatek „ADR” dopisany dawniej z samego słowa w opisie
    assert _why("", extras="monitoring, ADR") == "ADR" and _why("33 pal", extras="ADR") == "ADR"


@pytest.mark.parametrize("text", ["TAILIFT FOR UNLOAD", "TAILIFT NEED 4ldm", "tai lift", "taillift", "tail lift", "Tail-lift", "Winda! Zapraszam!", "wymagana windą", "mit Hebebühne",
                                  "load on truck with lfit and pallet truck"])
def test_tail_lift_spellings(text):
    assert _why(text) == "wymaga windy" and _why(text, FleetProfile(tail_lift=True)) == ""


@pytest.mark.parametrize("text", ["bez windy", "no tail lift", "winda niepotrzebna", "windows and doors", "Windau"])
def test_tail_lift_denied_or_absent(text):
    assert _why(text) == ""


def test_cooling_and_small_vehicle_only_offers_are_excluded():
    assert _why("5pal 120x100cm 1533kg Temp 2-8C food") == "wymaga chłodni (w opisie „Temp 2-8C”)"
    assert _why("+2/+8 C").startswith("wymaga chłodni") and _why("Kühlfahrzeug").startswith("wymaga chłodni")
    assert _why("Temp 2-8C", FleetProfile(accepted_bodies=("firanka", "chłodnia"))) == ""
    assert _why("chłodnia lub firanka") == "" and _why("zał 12-16, 24 t") == "" and _why("temat: 5 palet") == ""
    for t in ("TYLKO SOLÓWKA DO 7,5T", "Na rozladunek duze auto nie wjedzie.", "BOX VAN NEEDED ONLY 5 pallets", "only solo"):
        assert _why(t).startswith("pojazd bez naczepy (w opisie"), t
        assert _why(t, FleetProfile(semi_trailer_only=False)) == ""
    for t in ("only PARTLOAD for Solo or Tautliner", "no small truck", "CADDY OK", "wystarczy bus", "no solo"):
        assert _why(t) == "", t


def test_plandeka_from_timocom_is_the_same_as_standard():
    assert _why(body="Plandeka") == "" and _why(body="Plandeka, Skrzynia") == "" and _why(body="Firanka (Tautliner)") == ""
    assert _why(body="Chłodnia") == "nadwozie: Chłodnia" and _why(body="Jumbo") == "nadwozie: Jumbo"
    assert _why(body="Plandeka", fleet=FleetProfile(accepted_bodies=("chłodnia",))) == "nadwozie: Plandeka"
    assert _why("Need MEGA", FleetProfile(accepted_bodies=("firanka", "standard"))) == "nadwozie: mega" and _why("Need MEGA") == ""
    assert _why("mega, standard ok", FleetProfile(accepted_bodies=("firanka", "standard"))) == ""


def test_other_requirements_are_only_listed_for_the_dispatcher():
    got = {t: needs.to_ask(t) for t in ("wymagane najazdy!!", "POTRZEBUJEMY HDS", "podwójna obsada", "wymiana palet", "BEZ WYMIANY PALET", "Brak konieczności wymiany palet", "NO PALLET CHANGE",
                                        "pallet change!", "clenie kolo zaladunku", "DIRECT 1:2", "SENT", "sent by mail", "33 pal")}
    assert got["wymagane najazdy!!"] == "najazdy" and got["POTRZEBUJEMY HDS"] == "HDS / dźwig" and got["podwójna obsada"] == "podwójna obsada"
    assert got["wymiana palet"] == got["pallet change!"] == "wymiana palet" and got["clenie kolo zaladunku"] == "odprawa celna" and got["SENT"] == "SENT"
    assert got["DIRECT 1:2"].startswith("bez łączenia")
    assert not any(got[t] for t in ("BEZ WYMIANY PALET", "Brak konieczności wymiany palet", "NO PALLET CHANGE", "sent by mail", "33 pal"))
    assert order_needs({"description": "wymagane najazdy"}) == "w opisie: najazdy" and order_needs({"description": None}) == ""
    assert _why("wymagane najazdy, wymiana palet") == ""


def test_loading_to_unloading_ratio_and_added_places_mean_extra_stops():
    assert extra_stops_mention("maszyny 6:1 https://x") == "6:1" and extra_stops_mention("DIRECT 1:2") == "1:2" and extra_stops_mention("2:3")
    assert extra_stops_mention("+ load FR25220") and extra_stops_mention("+ de31860") and extra_stops_mention("Zoll Stop BE-3600 Genk")
    for t in ("1:1 dostawa", "zal 8:30", "godz. 12:30-14:00", "+48 604 097", "skala 1:25", "120+80"):
        assert extra_stops_mention(t) == "", t


# ------------------------------------------------------------------ LDM, którego nie ma w ofercie
def test_missing_ldm_uses_pallets_from_the_description_and_never_exceeds_a_trailer():
    df = _frame([{"weight_t": 4.0, "ldm": 2.29, "description": "13 ep"},                                 # LDM wyliczone z wagi: 13 europalet to 5,2 LDM
                 {"weight_t": 24.0, "ldm": 13.71},                                                       # 24 t bez LDM: pełna naczepa, nie „ponad naczepę”
                 {"weight_t": 0.06, "ldm": 0.03, "defaults_used": "LDM"},                                # paczka: najmniej jedna paleta
                 {"weight_t": 4.0, "ldm": 3.0, "description": "13 ep"},                                  # LDM podany w ofercie wygrywa z opisem
                 {"weight_t": 1.0, "ldm": 0.57, "description": "2 pal 240x120"},                         # wymiary dają więcej niż liczba palet
                 {"weight_t": 25.0, "ldm": 10.0}])
    out = apply_cargo_rules(df, CargoRules())
    assert out["ldm"].tolist() == [5.2, 13.6, 0.4, 3.0, 2.4, 13.6]
    assert "LDM nie podany w ofercie: 5,2 (13 pal. × 0,4)" in out["defaults_used"][0] and "pełna naczepa" in out["defaults_used"][1]
    assert out["ldm_orig"].isna().tolist() == [True, True, True, True, True, False]
    assert effective_ldm(None, 24.0) == 13.6 and effective_ldm(10.0, 25.0) == 13.6
    assert needs.pallets("1GB + 1 EP, 1900kg") == 2 and needs.pallets("120x80 pal") == 0 and needs.pallets("8/10EP") == 0


def test_table_with_only_weight_or_only_ldm_is_filled_from_the_other_value():
    df = clean_edited(_frame([{"weight_t": None, "ldm": 2.0}, {"weight_t": 3.5, "ldm": None}, {"weight_t": None, "ldm": None}]))
    assert df["weight_t"].tolist() == [3.5, 3.5, 24.0] and df["ldm"].tolist() == [2.0, 2.0, 13.6]


def test_part_load_marked_as_ftl_becomes_ltl_only_when_the_text_says_so():
    assert part_load_type("FTL", 1.8, "3 pal 120x120 / part load") and part_load_type("FTL", 0.85, "DOŁADUNEK") and part_load_type("FTL", 1.0, "można doładować")
    assert not part_load_type("FTL", 13.6, "DOŁADUNEK") and not part_load_type("FTL", 2.0, "2 pal") and not part_load_type("FTL", 2.0, "bez doładunku")
    assert not part_load_type("FTL", 2.0, "bezpośrednio, bez doładunków") and not part_load_type("LTL", 2.0, "part load")


# ------------------------------------------------------------------ daty i ceny z tekstu
def test_dates_without_a_year_take_the_nearest_one():
    assert find_dates("04.01.", date(2026, 12, 15)) == [date(2027, 1, 4)] and find_dates("28.12.", date(2027, 1, 3)) == [date(2026, 12, 28)]
    assert find_dates("20.12.", date(2026, 12, 15)) == [date(2026, 12, 20)] and find_dates("04.01.2026", date(2026, 12, 15)) == [date(2026, 1, 4)]


def test_price_per_ton_is_multiplied_by_the_weight_from_the_offer():
    row = "Firma X\tDE 10115 Berlin\t30.10.\tFR 75001 Paris\t02.11.\t24 t\t13,6 ldm\t1050 km\t{}"
    df = parse_orders(row.format("50 EUR/t"))
    assert len(df) == 1 and df.loc[0, "price_eur"] == 1200.0 and "50 EUR/t × 24 t" in df.loc[0, "defaults_used"]
    plain = parse_orders(row.format("1500 EUR"))
    assert plain.loc[0, "price_eur"] == 1500.0


# ------------------------------------------------------------------ miniona data, niemożliwy dystans, duplikaty
def test_expired_offers_are_excluded_unless_the_whole_set_is_old_or_the_order_is_ours():
    today = date(2026, 12, 16)
    rows = [{"load_date": date(2026, 12, 15)}, {"load_date": date(2026, 12, 16)}, {"load_date": date(2026, 12, 17)}, {"load_date": date(2026, 12, 14), "load_to": pd.Timestamp("2026-12-18 23:59")},
            {"load_date": date(2026, 12, 14)}]
    df = _frame(rows).assign(prefer=[False, False, False, False, True])
    assert flag_expired(df, today)["expired"].tolist() == ["data załadunku minęła (15.12)", "", "", "", ""]
    assert flag_expired(_frame(rows), date(2027, 1, 5))["expired"].tolist() == [""] * 5                        # cały zestaw z przeszłości = archiwum


def _run(rows, **kw):
    return analyze_orders(clean_edited(_frame(rows)), DEFAULT_RULES, True, FleetProfile(), kw.pop("dup", DupParams()), CostParams(), kw.pop("ratio", 2.0), Geo(), cargo=CargoRules(), **kw)


def test_expired_reason_goes_through_the_analysis():
    out, use, _ = _run([{"load_date": date(2026, 12, 15)}, {"load_date": date(2026, 12, 20), "end_postal": "69001"}, {"load_date": date(2026, 12, 21), "end_postal": "33000"}], today=date(2026, 12, 16))
    assert out["exclusion"].tolist() == ["data załadunku minęła (15.12)", "", ""] and use.tolist() == [False, True, True]


def test_offer_distance_shorter_than_a_straight_line_is_not_used():
    out, _, _ = _run([{"distance_km": 300.0}, {"distance_km": 1050.0, "end_postal": "69001"}])                 # DE 10115 -> FR 75001: w linii prostej ok. 880 km
    good, _, _ = _run([{"distance_km": None}])
    assert "w linii prostej" in out.loc[0, "bad_km"] and out.loc[1, "bad_km"] == ""
    assert out.loc[0, "profit_single_eur"] == good.loc[0, "profit_single_eur"]
    assert km_issue(300, None) == "" and km_issue(None, 900) == "" and km_issue(30, 60) == ""


def test_when_one_duplicate_drops_out_the_whole_group_does():
    """Decyzja użytkownika: duplikaty to jeden ładunek, więc gdy odpada jedna z ofert, odpadają wszystkie."""
    # wzorzec odpada później (limit szacunku): jego duplikaty nie wracają
    rows = [{"ldm": 9.0, "weight_t": 3.0, "price_eur": None, "distance_km": 1050.0}, {"ldm": 4.0, "weight_t": 3.0, "price_eur": None, "distance_km": 1050.0}]
    out, use, _ = _run(rows, ratio=1.2)
    assert "x koszt zlecenia" in out.loc[0, "exclusion"] and out.loc[1, "exclusion"] == "duplikat T0" and not use.any()
    # odpada duplikat (nadwozie), także z inną wagą: oferta, która miała zostać, odpada razem z nim; inne trasy zostają
    out, use, _ = _run([{"weight_t": 5.0, "ldm": 4.0}, {"weight_t": 15.0, "ldm": 10.0, "body": "chłodnia", "extras": "ADR"}, {"end_postal": "69001"}])
    assert use.tolist() == [False, False, True] and out.loc[0, "exclusion"].startswith("odrzucone razem z duplikatem (T1: nadwozie")
    # miniona data jednej z kopii działa tak samo
    out, use, _ = _run([{"load_date": date(2026, 12, 15)}, {"load_date": date(2026, 12, 15), "load_to": pd.Timestamp("2026-12-18 23:59")},
                        {"load_date": date(2026, 12, 20), "end_postal": "69001"}, {"load_date": date(2026, 12, 21), "end_postal": "33000"}], today=date(2026, 12, 16))
    assert use.tolist() == [False, False, True, True] and "T0: data załadunku minęła" in out.loc[1, "exclusion"]


def test_adr_in_some_of_the_duplicates_leaves_one_offer_without_it():
    """Decyzja użytkownika: ADR ma tylko część kopii = zostaje jedna z tych bez ADR (z informacją do sprawdzenia); ADR we wszystkich = odpadają wszystkie."""
    rows = [{"weight_t": 5.0, "ldm": 4.0, "price_eur": 1900.0, "extras": "ADR"}, {"weight_t": 5.0, "ldm": 4.0, "price_eur": 1500.0}, {"weight_t": 5.0, "ldm": 4.0, "price_eur": 1600.0}]
    out, use, _ = _run(rows)
    assert use.tolist() == [False, False, True] and out.loc[2, "needs"] == "w duplikacie T0: ADR"           # najlepsza z ofert bez ADR, choć ta z ADR płaci więcej
    assert out.loc[0, "exclusion"] == "ADR, duplikat T2" and out.loc[1, "exclusion"] == "duplikat T2"
    _, use, _ = _run([{**r, "extras": "ADR"} for r in rows])
    assert not use.any()


def test_a_copy_without_a_price_or_a_confirmed_order_does_not_drop_the_group():
    out, use, _ = _run([{"price_eur": None, "load_type": "FTL", "ldm": 13.6, "weight_t": 20.0}, {"load_type": "FTL", "ldm": 13.6, "weight_t": 20.0, "price_eur": 1500.0}])
    assert use.tolist() == [False, True] and out.loc[0, "exclusion"].startswith("bez ceny")               # brak ceny w jednym ogłoszeniu to nie wada ładunku
    ours = clean_edited(_frame([{"weight_t": 5.0, "ldm": 4.0}, {"weight_t": 5.0, "ldm": 4.0, "extras": "ADR"}])).assign(prefer=[True, False])
    out, use, _ = analyze_orders(ours, DEFAULT_RULES, True, FleetProfile(), DupParams(), CostParams(), 2.0, Geo(), cargo=CargoRules())
    assert use.tolist() == [True, False] and out.loc[0, "needs"] == "w duplikacie T1: ADR"                 # „Sprawdzone” zostaje, ale z informacją do sprawdzenia


def test_ftl_offer_on_the_same_route_replaces_the_part_load():
    out, use, _ = _run([{"weight_t": 5.0, "ldm": 4.0, "price_eur": 700.0}, {"load_type": "FTL", "ldm": 13.6, "weight_t": 24.0, "price_eur": 1500.0}])
    assert use.tolist() == [False, True] and out.loc[0, "exclusion"] == "duplikat T1"


def test_near_zero_weight_and_ldm_are_flagged_but_small_parcels_are_not():
    out, use, _ = _run([{"weight_t": 0.01, "ldm": 0.01, "price_eur": 800.0}, {"weight_t": 0.05, "ldm": 0.4, "end_postal": "69001"}, {"weight_t": 0.02, "ldm": 13.6, "end_postal": "33000"}])
    assert use.all() and out["tiny"].tolist() == ["w ofercie 0,01 LDM i 0,01 t", "", "w ofercie 13,6 LDM i 0,02 t"]


def test_analysis_summary_splits_missing_prices_and_reports_an_archival_set(tmp_path, monkeypatch):
    from ltl import sim_service
    from ltl.sim_service import SimService
    from ltl.storage import Store
    monkeypatch.setattr(sim_service, "Geocoder", lambda online=True: _SvcGeo())
    svc = SimService(Store(str(tmp_path / "t.db")))
    monkeypatch.setattr(SimService, "_analysis_key", lambda self, name, p, df, online, geo: f"{self.today()}")
    base = {"source": "Trans.eu", "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001", "load_date": "2026-12-10", "unload_date": "2026-12-12",
            "weight_t": 3.0, "ldm": 2.0, "distance_km": 1000.0, "price_eur": 1000.0, "client": "K", "load_type": "LTL"}
    rows = [{**base, "id": "A"}, {**base, "id": "B", "load_type": "FTL", "ldm": 13.6, "price_eur": None, "end_postal": "69001"},
            {**base, "id": "C", "ldm": 0.5, "price_eur": None, "end_postal": "33000", "load_date": "2026-12-20"}, {**base, "id": "D", "end_postal": "13001", "load_date": "2026-12-21", "unload_date": "2026-12-23"},
            {**base, "id": "E", "end_postal": "59000", "load_date": "2026-12-21", "unload_date": "2026-12-23"}]
    day = {"now": date(2026, 12, 1)}
    monkeypatch.setattr(SimService, "today", staticmethod(lambda: day["now"]))
    s = svc.analyze(None, rows, online=False)["summary"]
    assert {x["label"]: x["count"] for x in s["no_price"]} == {"FTL bez ceny": 1, "szacunek poniżej minimum reguły": 1} and s["archival"] == 0
    day["now"] = date(2026, 12, 15)                                  # A i B minęły (2 z 5): odpadają
    s = svc.analyze(None, rows, online=False)["summary"]
    assert {"reason": "data załadunku minęła", "count": 2} in s["reasons"] and s["archival"] == 0
    day["now"] = date(2027, 1, 10)                                   # minęły wszystkie: zestaw archiwalny, nic nie odpada za datę
    s = svc.analyze(None, rows, online=False)["summary"]
    assert s["archival"] == 5 and not any(r["reason"].startswith("data") for r in s["reasons"])


class _SvcGeo(Geo):
    cache: dict = {}

    def cache_report(self):
        return {}
