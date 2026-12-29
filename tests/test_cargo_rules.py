"""Reguły ładunku (1 LDM = 1,75 t, zaznaczanie ciężkich ofert, limity zestawu 15,6 LDM / 26 t) oraz cena szacunkowa dla ofert poniżej progu 250 EUR."""
from datetime import date

import pandas as pd
import pytest

from ltl.cargo import CargoRules, apply_cargo_rules, effective_ldm, heavy_text, is_heavy
from ltl.costs import CostParams
from ltl.duplicates import DupParams
from ltl.eligibility import FleetProfile
from ltl.ingest import clean_edited
from ltl.parsers import COLUMNS, WINDOW_COLUMNS
from ltl.pipeline import analyze_orders
from ltl.pricing import DEFAULT_RULES, ShortRule, apply_price_rules, limit_estimates_by_cost

COORDS = {("DE", "10115"): (52.52, 13.40), ("PL", "66-400"): (52.73, 15.23), ("FR", "75001"): (48.86, 2.35), ("DE", "20095"): (53.55, 10.0),
          ("FR", "69001"): (45.76, 4.84), ("DE", "80331"): (48.14, 11.58), ("FR", "13001"): (43.30, 5.37), ("DE", "50667"): (50.94, 6.96),
          ("FR", "33000"): (44.84, -0.58), ("DE", "04109"): (51.34, 12.37), ("FR", "59000"): (50.63, 3.06)}


class Geo:
    """Geokoder bez sieci: znane kody mają współrzędne, reszta = środek kraju."""
    def prefetch(self, pairs, progress=None):
        return {"missing": 0}

    def locate(self, country, postal, city=""):
        return (*COORDS[(country, postal)], "baza") if (country, postal) in COORDS else (50.0, 10.0, "kraj")

    def save(self):
        pass


def _frame(rows):
    """Tabela zleceń w układzie ``parsers.COLUMNS``; domyślnie DE 10115 -> FR 75001, 3 t, 2 LDM, 1000 km, 1000 EUR (każdy wiersz może to nadpisać)."""
    base = dict(source="Timocom", start_country="DE", start_postal="10115", start_city="", end_country="FR", end_postal="75001", end_city="",
                load_date=date(2026, 12, 10), unload_date=date(2026, 12, 12), weight_t=3.0, ldm=2.0, distance_km=1000.0, price_eur=1000.0,
                client="Klient", load_type="LTL", vehicles="", body="", extras="", description="", status="OK", defaults_used="")
    df = pd.DataFrame([{**base, "id": f"T{i}", **r} for i, r in enumerate(rows)]).reindex(columns=COLUMNS)
    for c in WINDOW_COLUMNS:
        df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def _analyze(rows, cargo=CargoRules(), min_offer=0.0, short=None, est_ratio=0.0, use_est=True):
    df = clean_edited(_frame(rows))
    return analyze_orders(df, DEFAULT_RULES, use_est, FleetProfile(), DupParams(enabled=False), CostParams(), est_ratio, Geo(),
                          short=short, cargo=cargo, min_offer_eur=min_offer)


# ------------------------------------------------------------------ 1 LDM = 1,75 t
def test_ldm_is_recalculated_from_weight_when_they_do_not_match():
    df = _frame([{"weight_t": 10.0, "ldm": 3.0},       # 3,33 t na 1 LDM: za dużo jak na 3 LDM -> 10 / 1,75 = 5,71 LDM
                 {"weight_t": 5.0, "ldm": 5.0},        # 1 t/LDM: ładunek lekki, LDM z oferty zostaje (metry ładowne nie „kurczą się”)
                 {"weight_t": 24.0, "ldm": 13.6},      # pełna naczepa = 1,76 t/LDM: rozbieżność do 2% jest zgodna, bez zmian
                 {"weight_t": 7.0, "ldm": None}])      # brak LDM: z wagi
    out = apply_cargo_rules(df, CargoRules())
    assert out["ldm"].round(2).tolist() == [5.71, 5.0, 13.6, 4.0]
    assert out["ldm_orig"][0] == 3.0 and pd.isna(out["ldm_orig"][1]) and pd.isna(out["ldm_orig"][2])
    assert "LDM 3 → 5,71" in out["defaults_used"][0] and "waga 10 t ÷ 1,75 t/LDM" in out["defaults_used"][0]
    assert out["defaults_used"][1] == "" and out["defaults_used"][2] == "" and "LDM z wagi: 4" in out["defaults_used"][3]
    assert out["t_per_ldm"].tolist() == [1.75, 1.0, 1.76, 1.75]
    off = apply_cargo_rules(df, CargoRules(t_per_ldm=0.0))                           # przelicznik 0 = bez przeliczania
    assert off["ldm"].round(2).tolist()[:3] == [3.0, 5.0, 13.6] and off["ldm_orig"].isna().all()
    # ta sama reguła dla pojedynczej wartości (Kalkulator: ręczne dodanie i edycja)
    assert effective_ldm(3.0, 10.0, 1.75) == 5.71 and effective_ldm(5.0, 5.0, 1.75) == 5.0 and effective_ldm(None, 7.0, 1.75) == 4.0
    assert effective_ldm(2.0, None, 1.75) == 2.0 and effective_ldm(3.0, 10.0, 0) == 3.0


def test_missing_ldm_or_weight_is_filled_with_the_same_conversion():
    from ltl.parsers import parse_raw, to_dataframe
    text = "DE 20095 Hamburg\tFR 75001 Paris\t10.12\t7,00\t\t1050 km\t900 EUR\tFirma X\n"
    raw = parse_raw(text)
    df = to_dataframe(raw, "Timocom")
    assert df.loc[0, "weight_t"] == 7.0 and df.loc[0, "ldm"] == 4.0           # 7 t / 1,75 (dawniej 7 / 24 x 13,6 = 3,97)
    assert to_dataframe(raw, "Timocom", t_per_ldm=2.0).loc[0, "ldm"] == 3.5


# ------------------------------------------------------------------ ciężkie oferty: zaznaczone, nie wykluczone
def test_heavy_offers_are_flagged_and_stay_in_the_search():
    rows = [{"weight_t": 3.0, "ldm": 2.0, "start_postal": "20095", "end_postal": "69001"},      # 1,5 t/LDM: norma
            {"weight_t": 3.4, "ldm": 2.0, "start_postal": "80331", "end_postal": "13001"},      # 1,7 t/LDM: ciężka, ale w granicach przelicznika
            {"weight_t": 10.0, "ldm": 3.0, "start_postal": "50667", "end_postal": "33000"},     # 3,3 t/LDM: LDM przeliczone i ciężka
            {"weight_t": 2.0, "ldm": 2.0, "start_postal": "04109", "end_postal": "59000"}]
    out, use, _ = _analyze(rows)
    assert out["heavy"].tolist() == [False, True, True, False]
    assert use.tolist() == [True] * 4 and (out["exclusion"] == "").all()                         # ciężka oferta niczego nie wyklucza
    assert out.loc[2, "ldm"] == 5.71 and out.loc[2, "ldm_orig"] == 3.0
    assert is_heavy(3.2, 2.0) and not is_heavy(3.0, 2.0) and not is_heavy(3.4, 2.0, warn=0) and not is_heavy(None, 2.0)
    assert "Ciężki ładunek: 1.70 t na 1 LDM" in heavy_text(3.4, 2.0) and "LDM przeliczone z wagi: 3 → 5,71" in heavy_text(10.0, 5.71, ldm_orig=3.0)
    assert heavy_text(3.0, 2.0) == ""
    quiet, _, _ = _analyze(rows, cargo=CargoRules(warn_t_per_ldm=0.0))                           # 0 = bez zaznaczania
    assert not quiet["heavy"].any()


def test_full_truck_offers_are_not_marked_heavy_and_absurd_weights_are_not_recalculated():
    """Pełna naczepa (typ FTL albo więcej niż 11,9 LDM) ma z natury ok. 1,76 t na LDM - nie jest zaznaczana jako ciężka (inaczej zaznaczone byłyby prawie wszystkie FTL).
    Waga ponad limit zestawu (np. pomyłka 1100 t zamiast kg) nie jest przeliczana na absurdalne LDM - oferta i tak jest „za duża dla naczepy”."""
    df = _frame([{"weight_t": 24.0, "ldm": 13.6, "load_type": "FTL"},           # 1,76 t/LDM, FTL
                 {"weight_t": 20.0, "ldm": 11.0, "load_type": "FTL"},           # typ FTL: LDM przeliczone (1,82 t/LDM), ale nie zaznaczamy
                 {"weight_t": 22.0, "ldm": 12.5, "load_type": "LTL"},           # > 11,9 LDM = FTL także bez typu z oferty
                 {"weight_t": 9.0, "ldm": 5.0, "load_type": "LTL"},             # 1,8 t/LDM, ładunek częściowy: ciężki
                 {"weight_t": 1100.0, "ldm": 0.8, "load_type": "FTL"}])         # pomyłka w wadze
    out = apply_cargo_rules(df, CargoRules())
    assert out["heavy"].tolist() == [False, False, False, True, False]
    assert out["ldm"].tolist() == [13.6, 11.43, 12.5, 5.14, 0.8]                              # 1,82 i 1,8 t/LDM (ponad 2% od 1,75): LDM = tony / 1,75; pełna naczepa 1,76 bez zmian
    assert out["ldm_orig"].tolist()[0] != out["ldm_orig"].tolist()[0] and out["ldm_orig"][1] == 11.0 and out["ldm_orig"][3] == 5.0
    assert out["status"].tolist() == ["OK", "OK", "OK", "OK", "Za duże dla naczepy"] and "waga 1100 t > 26 t" in out["defaults_used"][4]
    assert is_heavy(24.0, 13.6) is False and is_heavy(20.0, 11.0, load_type="FTL") is False and is_heavy(9.0, 5.0, load_type="LTL") is True


def test_recalculated_ldm_feeds_the_price_estimate():
    row = [{"weight_t": 10.0, "ldm": 3.0, "price_eur": None}]
    with_rule, use, _ = _analyze(row)
    assert with_rule.loc[0, "price_used_eur"] == pytest.approx(5.71 * 200, abs=0.01) and use[0]      # Europa: 200 EUR/LDM x LDM po przeliczeniu
    plain, _, _ = _analyze(row, cargo=None)
    assert plain.loc[0, "price_used_eur"] == 600.0 and "heavy" not in plain.columns                  # bez reguł ładunku tabela jest taka jak dawniej


# ------------------------------------------------------------------ limity zestawu
def test_set_limits_follow_the_settings_and_correct_a_stale_status():
    df = _frame([{"weight_t": 20.0, "ldm": 14.0, "status": "Za duże dla naczepy", "defaults_used": "LDM 14 > 13.6"},   # status z dawnego limitu 13,6
                 {"weight_t": 27.0, "ldm": 8.0},
                 {"weight_t": 20.0, "ldm": 16.0}])
    out = apply_cargo_rules(df, CargoRules())                                                    # 15,6 LDM / 26 t
    assert out["status"].tolist() == ["OK", "Za duże dla naczepy", "Za duże dla naczepy"]
    assert out["defaults_used"][0] == "" and "waga 27 t > 26 t" in out["defaults_used"][1] and "LDM 16 > 15.6" in out["defaults_used"][2]
    old = apply_cargo_rules(df, CargoRules(max_ldm=13.6, max_weight_t=24.0))
    assert old["status"][0] == "Za duże dla naczepy" and "LDM 14 > 13.6" in old["defaults_used"][0]
    assert clean_edited(df)["status"].tolist() == ["OK", "Za duże dla naczepy", "Za duże dla naczepy"]       # tabela po ręcznej edycji: te same limity
    assert clean_edited(df, 13.6, 24.0)["status"][0] == "Za duże dla naczepy"


def test_trailer_limit_is_enforced_in_every_point_of_the_route():
    from ltl.optimizer import OptimizerParams, find_best_combinations
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_ltl import _orders
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 7.0, 12.0, 1500), ("B", 52.52, 13.5, 48.8, 2.40, 7.0, 12.0, 1500)]     # dwa pakunki po 7 LDM
    df = _orders(rows)
    two, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=300))
    assert two and {"A", "B"} <= set(two[0].order_ids) and two[0].peak_ldm == 14.0 and two[0].peak_weight_t == 24.0      # 14 LDM / 24 t mieści się w 15,6 / 26
    one, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=300, max_ldm=13.6, max_weight_t=24.0))
    assert all(len(v.order_ids) == 1 for v in one)                                               # dawny limit 13,6 LDM nie pozwalał na dwa
    heavy = _orders([("C", 52.5, 13.4, 48.9, 2.35, 7.0, 13.5, 1500), ("D", 52.52, 13.5, 48.8, 2.40, 7.0, 13.5, 1500)])
    three, _ = find_best_combinations(heavy, CostParams(), OptimizerParams(max_detour_km=300))
    assert all(len(v.order_ids) == 1 for v in three)                                             # 27 t > 26 t: waga wyznacza limit


# ------------------------------------------------------------------ oferta poniżej progu = cena szacunkowa
def test_offer_below_the_threshold_is_priced_like_an_offer_without_price():
    df = _frame([{"price_eur": 100.0, "ldm": 3.0}, {"price_eur": 249.99, "ldm": 3.0}, {"price_eur": 250.0, "ldm": 3.0}, {"price_eur": 400.0, "ldm": 3.0}])
    out = apply_price_rules(df, DEFAULT_RULES, True, None, 250.0)
    assert out["price_kind"].tolist() == ["szacunek", "szacunek", "oferta", "oferta"]
    assert out["price_used_eur"].tolist() == [600.0, 600.0, 250.0, 400.0]                        # Europa: 3 LDM x 200 EUR; od progu cena z oferty zostaje
    assert out["price_note"][0].startswith("Cena z oferty 100 EUR jest poniżej progu 250 EUR - użyto szacunku. Szacunek wg reguły „Europa”")
    assert out["price_eur"].tolist() == [100.0, 249.99, 250.0, 400.0] and out["price_rule"].tolist() == ["Europa", "Europa", "", ""]
    assert apply_price_rules(df, DEFAULT_RULES, True, None, 0.0)["price_kind"].eq("oferta").all()     # 0 = wyłączone
    assert apply_price_rules(df, DEFAULT_RULES, False, None, 250.0)["price_kind"].eq("oferta").all()  # szacunki wyłączone: cena z oferty


def test_low_offer_keeps_its_price_when_no_estimate_is_possible():
    df = _frame([{"price_eur": 100.0, "start_country": "DE", "end_country": "DE", "ldm": 3.0},       # krajowa: żadna reguła nie pasuje
                 {"price_eur": 100.0, "ldm": 13.0, "load_type": "FTL"},                              # FTL nie dostaje szacunku
                 {"price_eur": 100.0, "ldm": 1.0}])                                                  # 1 LDM x 200 = 200 EUR < minimum reguły 500
    out = apply_price_rules(df, DEFAULT_RULES, True, None, 250.0)
    assert out["price_kind"].tolist() == ["oferta"] * 3 and out["price_used_eur"].tolist() == [100.0] * 3
    assert out["price_rule"].tolist() == [""] * 3 and out["price_note"].tolist() == [""] * 3
    # oferta bez ceny w tych samych przypadkach nadal jest „bez ceny” (dotychczasowe zachowanie)
    none = apply_price_rules(df.assign(price_eur=None), DEFAULT_RULES, True, None, 250.0)
    assert none["price_kind"].tolist() == ["brak"] * 3


def test_an_estimate_never_lowers_the_price_of_a_real_offer():
    """Szacunek zastępuje niską cenę z oferty tylko wtedy, gdy jest od niej wyższy (np. przy progu 400 EUR oferta 390 EUR nie spada do szacunku 300 EUR)."""
    df = _frame([{"price_eur": 390.0, "ldm": 3.0, "distance_km": 200.0},                 # krótka trasa: 300 EUR < 390 EUR
                 {"price_eur": 390.0, "ldm": 3.0, "distance_km": 1000.0},                # Europa: 600 EUR > 390 EUR
                 {"price_eur": 100.0, "ldm": 3.0, "distance_km": 200.0}])                # krótka trasa: 300 EUR > 100 EUR
    out = apply_price_rules(df, DEFAULT_RULES, True, ShortRule(), 400.0)
    assert out["price_kind"].tolist() == ["oferta", "szacunek", "szacunek"] and out["price_used_eur"].tolist() == [390.0, 600.0, 300.0]
    cheap = tuple(r.__class__(r.label, r.direction, r.country, 100.0, 0.0, r.enabled, r.exceptions) for r in DEFAULT_RULES)         # stawka 100 EUR/LDM: szacunek 300 EUR
    low = apply_price_rules(_frame([{"price_eur": 390.0, "ldm": 3.0}]), cheap, True, None, 400.0)
    assert low.loc[0, "price_kind"] == "oferta" and low.loc[0, "price_used_eur"] == 390.0
    # drugi przebieg po odległości z położenia kodów działa tak samo
    near = [{"price_eur": 390.0, "ldm": 3.0, "distance_km": None, "end_country": "PL", "end_postal": "66-400"}]
    keep, _, _ = _analyze(near, min_offer=400.0, short=ShortRule())
    assert keep.loc[0, "price_kind"] != "szacunek" or keep.loc[0, "price_used_eur"] > 390.0


def test_short_route_rule_prices_a_low_offer_and_a_failed_estimate_returns_the_offer_price():
    short = ShortRule()
    df = _frame([{"price_eur": 100.0, "ldm": 3.0, "distance_km": 200.0}])
    out = apply_price_rules(df, DEFAULT_RULES, True, short, 250.0)
    assert out.loc[0, "price_used_eur"] == 300.0 and out.loc[0, "price_kind"] == "szacunek" and out.loc[0, "price_rule"].startswith("krótka trasa")
    assert out.loc[0, "price_note"].startswith("Cena z oferty 100 EUR jest poniżej progu 250 EUR")
    # szacunek odrzucony limitem kosztów (przychód > 2 x koszt zlecenia): zostaje cena z oferty, bez wykluczenia - oferta bez ceny wypadłaby
    est = apply_price_rules(_frame([{"price_eur": 100.0, "ldm": 8.0}, {"price_eur": None, "ldm": 8.0, "start_postal": "20095"}]), DEFAULT_RULES, True, None, 250.0)
    est["exclusion"] = ""
    lim = limit_estimates_by_cost(est, pd.Series([100.0, 100.0]), CostParams(), 2.0)
    assert lim.loc[0, "price_kind"] == "oferta" and lim.loc[0, "price_used_eur"] == 100.0 and lim.loc[0, "exclusion"] == "" and lim.loc[0, "price_rule"] == ""
    assert lim.loc[1, "price_kind"] == "brak" and lim.loc[1, "exclusion"].startswith("bez ceny")


def test_analysis_prices_low_offers_and_second_pass_uses_the_estimated_distance():
    near = [{"price_eur": 100.0, "ldm": 3.0, "distance_km": None, "end_country": "PL", "end_postal": "66-400"}]      # DE 10115 -> PL 66-400: ok. 160 km z położenia kodów
    out, use, _ = _analyze(near, min_offer=250.0, short=ShortRule())
    assert out.loc[0, "price_kind"] == "szacunek" and out.loc[0, "price_used_eur"] == 300.0 and use[0]
    assert out.loc[0, "price_note"].startswith("Cena z oferty 100 EUR jest poniżej progu 250 EUR - użyto szacunku.")
    assert out.loc[0, "price_eur"] == 100.0                                                       # cena z oferty zostaje w kolumnie „Cena oferty”
    plain, _, _ = _analyze(near, min_offer=0.0, short=ShortRule())
    assert plain.loc[0, "price_kind"] == "oferta" and plain.loc[0, "price_used_eur"] == 100.0
    # szacunek za drogi względem kosztu zlecenia: zostaje cena z oferty i oferta nie wypada z wyszukiwania
    cheap, use2, _ = _analyze([{"price_eur": 100.0, "weight_t": 8.0, "ldm": 8.0, "distance_km": 170.0, "end_country": "PL", "end_postal": "66-400"}], min_offer=250.0, est_ratio=2.0, short=ShortRule(price_high=900.0))
    assert cheap.loc[0, "price_kind"] == "oferta" and cheap.loc[0, "price_used_eur"] == 100.0 and use2[0]


# ------------------------------------------------------------------ zamieniona waga i LDM (Timocom: „24 LDM / 13,6 t”) oraz rozładunek przed załadunkiem
def test_swapped_weight_and_ldm_are_corrected_flagged_and_stay_in_the_search():
    rows = [{"weight_t": 13.6, "ldm": 24.0, "load_type": "", "price_eur": 800.0},               # Timocom: LDM 24 > 15,6, a „waga” 13,6 -> zamiana: 24 t / 13,6 LDM
            {"weight_t": 24.0, "ldm": 13.6, "start_postal": "20095", "end_postal": "69001"},    # poprawna pełna naczepa: bez zmian
            {"weight_t": 20.0, "ldm": 16.0, "start_postal": "80331", "end_postal": "13001"},    # waga ponad limit LDM: nie zamieniamy, oferta „za duża”
            {"weight_t": 13.6, "ldm": 28.0, "start_postal": "50667", "end_postal": "33000"}]    # LDM 28 > limit wagi 26: po zamianie nadal za duże, więc bez zamiany
    out, use, _ = _analyze(rows)
    assert out["swapped"].tolist() == [True, False, False, False]
    assert (out.loc[0, "weight_t"], out.loc[0, "ldm"]) == (24.0, 13.6) and (out.loc[1, "weight_t"], out.loc[1, "ldm"]) == (24.0, 13.6)
    assert "zamienione miejscami" in out.loc[0, "quality_note"] and "LDM 24" in out.loc[0, "quality_note"] and out.loc[1, "quality_note"] == ""
    assert "waga i LDM zamienione" in out.loc[0, "defaults_used"]
    assert out.loc[0, "status"] != "Za duże dla naczepy" and "za duże" not in out.loc[0, "exclusion"]
    assert use.tolist() == [True, True, False, False] and "za duże dla naczepy" in out.loc[2, "exclusion"]
    again, _, _ = _analyze(out.assign(swapped=False)[COLUMNS + [c for c in WINDOW_COLUMNS if c not in COLUMNS]].to_dict("records"))
    assert not again["swapped"].any() and (again.loc[0, "weight_t"], again.loc[0, "ldm"]) == (24.0, 13.6)         # po poprawce nie zamienia drugi raz
    off, off_use, _ = _analyze(rows, cargo=CargoRules(fix_swapped=False))                           # wyłączone w ustawieniach: stare zachowanie
    assert not off["swapped"].any() and not off_use[0] and "za duże dla naczepy" in off.loc[0, "exclusion"]


def test_swap_setting_is_shared_and_reaches_the_cargo_rules():
    from ltl import runtime, settings
    assert "s_swapfix" in settings.GLOBAL_KEYS and settings.defaults()["s_swapfix"] is True
    assert runtime.cargo_rules(settings.defaults()).fix_swapped is True
    assert runtime.cargo_rules({**settings.defaults(), "s_swapfix": False}).fix_swapped is False


def test_unload_before_load_is_flagged_not_excluded_and_does_not_block_the_windows():
    from ltl.quality import date_issue, date_issue_text, flag_date_issues
    from ltl.schedule import ScheduleParams, order_windows
    rows = [{"load_date": date(2026, 12, 16), "unload_date": date(2026, 12, 14)},               # rozładunek 2 dni przed załadunkiem (Timocom)
            {"load_date": date(2026, 12, 16), "unload_date": date(2026, 12, 17), "start_postal": "20095", "end_postal": "69001"},
            {"load_date": date(2026, 12, 16), "unload_date": date(2026, 12, 16), "start_postal": "80331", "end_postal": "13001"},     # ten sam dzień: poprawne
            {"load_date": None, "unload_date": date(2026, 12, 14), "start_postal": "50667", "end_postal": "33000"}]                      # brak daty załadunku: bez ostrzeżenia
    out, use, _ = _analyze(rows)
    assert out["date_issue"].tolist() == [True, False, False, False] and use.tolist() == [True] * 4          # oferta wchodzi do zleceń
    assert "przed datą załadunku" in out.loc[0, "quality_note"] and out.loc[1, "quality_note"] == ""
    assert date_issue(date(2026, 12, 16), date(2026, 12, 14)) and not date_issue(None, date(2026, 12, 14)) and date_issue_text(date(2026, 12, 16), date(2026, 12, 17)) == ""
    assert flag_date_issues(out.iloc[0:0])["date_issue"].tolist() == []
    p = ScheduleParams()
    w = order_windows(out, p)
    assert w["T0"]["L"] is not None and w["T0"]["U"] is None                                       # data rozładunku pominięta w oknach czasowych
    assert w["T1"]["U"] is not None and w["T2"]["U"] is not None                                   # poprawne daty zachowują okno rozładunku


def test_order_with_unload_before_load_can_join_a_variant_with_time_windows_on():
    import sys
    from ltl.optimizer import OptimizerParams, TimeCtx, find_best_combinations
    from ltl.schedule import ScheduleParams, order_windows
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_ltl import _orders
    df = _orders([("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.52, 13.5, 48.8, 2.40, 6.0, 10, 1500)])
    df["load_date"] = date(2026, 12, 16)
    df["unload_date"] = [date(2026, 12, 19), date(2026, 12, 14)]                                    # B: rozładunek przed załadunkiem
    p = ScheduleParams()
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=300), time_ctx=TimeCtx(p, order_windows(df, p)))
    assert v and any("B" in x.order_ids for x in v) and any({"A", "B"} <= set(x.order_ids) for x in v)


# ------------------------------------------------------------------ ta sama oferta na dwóch giełdach: zostaje jedna, ale widać, że jest też na drugiej
def test_duplicate_from_the_other_exchange_is_shown_next_to_the_offer_that_stays():
    rows = [{"source": "Timocom", "price_eur": 1000.0, "client": "Alfa"},                                  # zostaje (cena z oferty)
            {"source": "Trans.eu", "price_eur": None, "client": ""},                                       # ta sama trasa i data: duplikat
            {"source": "Trans.eu", "price_eur": 800.0, "client": "", "start_postal": "20095", "end_postal": "69001"}]       # inna trasa: bez duplikatu
    df = clean_edited(_frame(rows))
    out, use, _ = analyze_orders(df, DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=True), CostParams(), 0.0, Geo(), cargo=CargoRules())
    assert use.tolist() == [True, False, True] and "duplikat T0" in out.loc[1, "exclusion"]
    assert out["dup_also"].tolist() == ["Trans.eu T1", "", ""]                                             # przy Timocom: „też na Trans.eu T1”
    assert "dup_also" not in analyze_orders(df, DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=True), CostParams(), 0.0, Geo())[0].columns   # bez ``cargo`` tabela jak we wzorcu


# ------------------------------------------------------------------ ręczna zmiana wariantu i posiadane zlecenia (obowiązkowe)
def _opt_orders(rows):
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_ltl import _orders
    df = _orders(rows)
    df["load_date"] = date(2026, 12, 16)
    df["unload_date"] = date(2026, 12, 19)
    return df


def test_manual_variant_is_built_for_any_set_of_orders_respecting_the_trailer_limit():
    from ltl.optimizer import OptimizerParams
    from ltl.variant_edit import build_variant
    df = _opt_orders([("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.52, 13.5, 48.8, 2.40, 6.0, 10, 1400), ("C", 52.4, 13.3, 48.95, 2.30, 5.0, 8, 900),
                      ("FAR", 40.4, -3.7, 38.7, -9.1, 6.0, 10, 1500)])
    opt = OptimizerParams()
    v, msg = build_variant(df, ["A", "B"], CostParams(), opt)
    assert v is not None and msg == "" and set(v.order_ids) == {"A", "B"} and v.peak_ldm == 12.0
    three, _ = build_variant(df, ["A", "B", "C"], CostParams(), opt)              # 17 LDM > 15,6, ale kolejność L A, U A, L B... mieści się: sprawdza optymalizator
    assert three is None or set(three.order_ids) == {"A", "B", "C"}
    far, _ = build_variant(df, ["A", "FAR"], CostParams(), opt)                   # limit objazdu nie obowiązuje: użytkownik wybrał zestaw
    assert far is not None and set(far.order_ids) == {"A", "FAR"}
    one, _ = build_variant(df, ["A"], CostParams(), opt)                          # jedno zlecenie też jest wariantem
    assert one is not None and one.order_ids == ["A"]
    big = _opt_orders([("X", 52.5, 13.4, 48.9, 2.35, 10.0, 12, 1500), ("Y", 52.52, 13.5, 48.8, 2.40, 10.0, 12, 1400)])         # 20 LDM razem, a oba załadunki przed rozładunkami
    tooLarge, why = build_variant(big, ["X", "Y"], CostParams(), opt)
    assert tooLarge is None or set(tooLarge.order_ids) == {"X", "Y"}
    none, why = build_variant(df, ["A", "ZZZ"], CostParams(), opt)
    assert none is None and "ZZZ" in why
    only_forced, why = build_variant(df, ["A"], CostParams(), opt, forced_ids=("A",))
    assert only_forced is None and "co najmniej jedno zlecenie z giełdy" in why


def test_forced_orders_stay_in_every_variant_and_count_toward_the_trailer_limit():
    from ltl.optimizer import OptimizerParams, find_best_combinations
    df = _opt_orders([("OWN", 52.5, 13.4, 48.9, 2.35, 8.0, 12, 500), ("B", 52.52, 13.5, 48.8, 2.40, 6.0, 10, 1400), ("C", 52.4, 13.3, 48.95, 2.30, 7.0, 9, 900),
                      ("D", 52.45, 13.45, 48.85, 2.33, 3.0, 5, 700)])
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=300, top_n=50), forced_ids=("OWN",))
    assert v and all("OWN" in x.order_ids for x in v)                              # obowiązkowe zlecenie jest w każdym wariancie
    assert all(x.peak_ldm <= 15.6 + 1e-9 for x in v) and not any({"OWN", "B", "C"} <= set(x.order_ids) for x in v)      # 8 + 6 + 7 LDM > 15,6: B i C razem z OWN się nie mieszczą


def test_owned_orders_are_mandatory_orders_with_defaults_and_warnings():
    from ltl.ownpoints import build_owned_orders
    out, notes = build_owned_orders([
        {"client": "Nasz klient", "country": "DE", "postal": "10115", "city": "Berlin", "drop_country": "FR", "drop_postal": "75001", "drop_city": "Paryż",
         "ldm": 4, "weight": 5, "price": 900, "date": date(2026, 12, 16), "unload_date": date(2026, 12, 18)},
        {"client": "", "country": "DE", "postal": "20095", "drop_country": "FR", "drop_postal": "69001"},                       # bez LDM i wagi: cała naczepa
        {"client": "X", "country": "DE", "postal": "80331"},                                                                    # brak rozładunku: pominięty z uwagą
        {"client": "", "country": "", "postal": "", "drop_postal": ""},                                                        # pusty wiersz edytora
        {"client": "Za duże", "country": "DE", "postal": "50667", "drop_country": "FR", "drop_postal": "33000", "ldm": 20}], lambda c, p: Geo().locate(c, p))
    assert out["id"].tolist() == ["O1", "O2"] and out["source"].tolist() == ["Posiadane", "Posiadane"]
    a, b = out.iloc[0], out.iloc[1]
    assert (a.client, a.start_city, a.end_city, a.price_eur, a.ldm, a.weight_t) == ("Nasz klient", "Berlin", "Paryż", 900.0, 4.0, 5.0)
    assert (a.load_date, a.unload_date) == (date(2026, 12, 16), date(2026, 12, 18)) and a.start_lat == 52.52 and a.end_lon == 2.35
    assert (b.ldm, b.weight_t, b.price_eur, b.client) == (13.6, 24.0, 0.0, "posiadane O2") and "bez ceny" in b.defaults_used
    assert len(notes) == 2 and "O3" in notes[0] and "kod pocztowy" in notes[0] and "nie mieści się" in notes[1]


# ------------------------------------------------------------------ duplikaty Timocom / Trans.eu: zostaje tylko oferta z Timocom
def test_timocom_wins_over_trans_eu_in_duplicates_and_takes_over_a_missing_price():
    rows = [{"source": "Trans.eu", "price_eur": 1200.0, "client": "", "ldm": 6.0, "weight_t": 8.0},       # Trans.eu z ceną z oferty...
            {"source": "Timocom", "price_eur": None, "client": "Alfa", "ldm": 6.0, "weight_t": 8.0},       # ...i ten sam ładunek z Timocom bez ceny
            {"source": "Trans.eu", "price_eur": 900.0, "start_postal": "20095", "end_postal": "69001"},     # inna trasa: bez duplikatu
            {"source": "Timocom", "price_eur": 700.0, "client": "Beta", "start_postal": "80331", "end_postal": "13001"},
            {"source": "Trans.eu", "price_eur": 650.0, "start_postal": "80331", "end_postal": "13001"}]    # duplikat Timocom z niższą ceną: zostaje Timocom
    df = clean_edited(_frame(rows))
    out, use, _ = analyze_orders(df, DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=True), CostParams(), 0.0, Geo(), cargo=CargoRules())
    assert use.tolist() == [False, True, True, True, False]                                                  # tylko Timocom z pary; Trans.eu wykluczone jako duplikat
    assert "duplikat T1" in out.loc[0, "exclusion"] and "duplikat T3" in out.loc[4, "exclusion"]
    assert out.loc[1, "price_eur"] == 1200.0 and out.loc[1, "price_kind"] == "oferta" and "cena 1200 EUR z duplikatu Trans.eu T0" in out.loc[1, "defaults_used"]   # cena z Trans.eu nie przepadła
    assert out.loc[3, "price_eur"] == 700.0 and "z duplikatu" not in out.loc[3, "defaults_used"]            # Timocom miał cenę: bez zmian
    assert out["dup_also"].tolist() == ["", "Trans.eu T0", "", "Trans.eu T4", ""]
    off, off_use, _ = analyze_orders(df, DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=False), CostParams(), 0.0, Geo(), cargo=CargoRules())
    assert off_use[0] and off.loc[1, "price_eur"] != 1200.0                                                  # duplikaty wyłączone: żadnych zmian
    # Timocom wykluczony z innego powodu (nadwozie): to ten sam ładunek, więc kopia z Trans.eu odpada razem z nim (decyzja użytkownika)
    rows2 = [{"source": "Timocom", "price_eur": 1000.0, "body": "chłodnia"}, {"source": "Trans.eu", "price_eur": 800.0}]
    out2, use2, _ = analyze_orders(clean_edited(_frame(rows2)), DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=True), CostParams(), 0.0, Geo(), cargo=CargoRules())
    assert use2.tolist() == [False, False] and out2.loc[1, "exclusion"].startswith("odrzucone razem z duplikatem (T0: nadwozie")


# ------------------------------------------------------------------ trasa powrotna: miejsce powrotu po ostatnim rozładunku
def test_return_point_adds_an_empty_leg_to_every_variant_and_changes_nothing_without_it():
    from ltl.optimizer import OptimizerParams, Stop, find_best_combinations
    from ltl.geo import ROAD_FACTOR, haversine_km
    df = _opt_orders([("A", 52.5, 13.4, 48.9, 2.35, 6.0, 8, 1500), ("B", 52.52, 13.5, 48.8, 2.40, 5.0, 7, 1200), ("C", 52.4, 13.3, 48.95, 2.30, 3.0, 4, 800)])
    opt = OptimizerParams(max_detour_km=300, top_n=20)
    plain, _ = find_best_combinations(df, CostParams(), opt)
    same, _ = find_best_combinations(df, CostParams(), opt, end=None)
    assert [(v.order_ids, round(v.profit, 6)) for v in plain] == [(v.order_ids, round(v.profit, 6)) for v in same]      # bez powrotu wynik jest taki jak dotąd
    home = Stop(order_id="RETURN", kind="R", country="PL", postal="00-001", city="", lat=52.23, lon=21.01)                 # baza w Warszawie, ładunki kończą się pod Paryżem
    back, _ = find_best_combinations(df, CostParams(), opt, end=home)
    assert back and all(v.stops[-1].kind == "R" and v.stops[-1] is home for v in back)
    by = {frozenset(v.order_ids): v for v in plain}
    for v in back:
        p = by[frozenset(v.order_ids)]
        last_unload = next(s for s in reversed(v.stops) if s.kind == "U")
        leg = float(haversine_km(last_unload.lat, last_unload.lon, home.lat, home.lon)) * ROAD_FACTOR
        assert v.empty_km >= p.empty_km - 1e-6 and v.total_km >= p.total_km and v.profit < p.profit                      # powrót = dodatkowe puste km i koszty
        assert abs(v.total_km - (p.total_km + leg)) < 400                                                                # dojazd do bazy (kolejność punktów może się różnić)
    assert [s.kind for s in back[0].stops].count("R") == 1 and back[0].stops[-2].kind == "U"


def test_reorder_stops_keeps_the_set_of_stops_and_respects_trailer_limits():
    """Ręczna kolejność przystanków (przeciąganie w „krok po kroku”): ten sam zestaw przystanków, start pierwszy, powrót ostatni, załadunek przed rozładunkiem,
    naczepa nigdy ponad limit LDM / t; numeracja kroków (``step_labels``) = S, 1, 2, 3... R, z punktem dodatkowym liczonym jak każdy inny przystanek."""
    from ltl.optimizer import OptimizerParams, Stop, Variant
    from ltl.variant_detail import step_labels
    from ltl.variant_edit import reorder_stops
    df = _opt_orders([("A", 52.5, 13.4, 48.9, 2.35, 8.0, 10, 1500), ("B", 52.52, 13.5, 48.8, 2.40, 8.0, 10, 1400)])
    st = lambda oid, kind: Stop(oid, kind, "DE", "10115", "x", 52.5, 13.4)           # noqa: E731
    stops = [st("START", "S"), st("A", "L"), st("A", "U"), st("P1", "W"), st("B", "L"), st("B", "U"), st("RETURN", "R")]
    assert step_labels(stops) == ["S", "1", "2", "3", "4", "5", "R"]                  # punkt dodatkowy ma numer, więc kolejne kroki zgadzają się z pinezkami
    assert step_labels(stops[1:-1]) == ["1", "2", "3", "4", "5"]
    import dataclasses
    kwargs = {f.name: 0 for f in dataclasses.fields(Variant) if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
    kwargs.update(order_ids=["A", "B"], stops=stops)
    var = Variant(**kwargs)
    ref = lambda ss: [{"kind": s.kind, "order_id": s.order_id} for s in ss]          # noqa: E731
    opt = OptimizerParams()
    same, why = reorder_stops(var, ref(stops), df, opt.max_ldm, opt.max_weight_t)
    assert same is not None and why == "" and [s.order_id for s in same.stops] == [s.order_id for s in stops] and same.peak_ldm == 8.0
    # punkt dodatkowy przed pierwszym zleceniem: dozwolone, zmienia tylko kolejność
    moved, _ = reorder_stops(var, ref([stops[0], stops[3], *stops[1:3], *stops[4:]]), df, opt.max_ldm, opt.max_weight_t)
    assert moved is not None and [s.order_id for s in moved.stops][:3] == ["START", "P1", "A"]
    # załadunek B przed rozładunkiem A: 16 LDM > 15,6 - naczepa nie wytrzyma
    over, why = reorder_stops(var, ref([stops[0], stops[1], stops[4], stops[2], stops[5], stops[3], stops[6]]), df, opt.max_ldm, opt.max_weight_t)
    assert over is None and "ponad limit" in why and "B" in why
    # rozładunek przed załadunkiem, ruszony start / powrót i lista z innego wariantu
    assert "rozładunek" in reorder_stops(var, ref([stops[0], stops[2], stops[1], *stops[3:]]), df, 99, 99)[1]
    assert "Start" in reorder_stops(var, ref([*stops[1:], stops[0]]), df, 99, 99)[1]
    assert "Powrót" in reorder_stops(var, ref([stops[0], stops[6], *stops[1:6]]), df, 99, 99)[1]
    assert "nie pasuje" in reorder_stops(var, ref(stops[:-1]), df, 99, 99)[1]


def test_checked_or_fixed_order_wins_the_duplicate_against_the_timocom_offer():
    """Status „Sprawdzone” / „Fix” (kolumna ``prefer``): przy tej samej ofercie na dwóch giełdach zostaje zlecenie, które ma status - także gdy domyślnie wygrałby Timocom;
    ale zlecenie wykluczone z innego powodu (tu: bez ceny) nie wypiera żywej oferty."""
    rows = [{"source": "Timocom", "price_eur": 1000.0, "client": "Alfa"}, {"source": "Trans.eu", "price_eur": 1000.0, "client": "Beta"}]
    run = lambda df: analyze_orders(df, DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=True), CostParams(), 0.0, Geo(), cargo=CargoRules())      # noqa: E731
    plain = run(clean_edited(_frame(rows)))
    assert plain[1].tolist() == [True, False] and "duplikat T0" in plain[0].loc[1, "exclusion"]                    # bez statusu: Timocom wygrywa
    df = clean_edited(_frame(rows)).assign(prefer=[False, True])
    out, use, _ = run(df)
    assert use.tolist() == [False, True] and "duplikat T1" in out.loc[0, "exclusion"]                               # Trans.eu ze statusem zostaje
    # zlecenie ze statusem, które samo nie przechodzi (bez ceny i bez szacunku), nie zabiera miejsca żywej ofercie
    rows2 = [{"source": "Timocom", "price_eur": 1000.0, "client": "Alfa"}, {"source": "Trans.eu", "price_eur": None, "client": "Beta", "load_type": "FTL", "ldm": 13.6, "weight_t": 24.0}]
    df2 = clean_edited(_frame(rows2)).assign(prefer=[False, True])
    out2, use2, _ = run(df2)
    assert use2.tolist() == [True, False] and "duplikat T0" in out2.loc[1, "exclusion"]


def test_over_standard_trailer_and_extra_points_reasons():
    from ltl.cargo import over_std_reason
    from ltl.offer_text import extra_stops_mention
    from ltl.quality import extra_points_reason
    rules = CargoRules()
    assert over_std_reason(13.6, 24.0, rules) == "" and over_std_reason(float("nan"), None, rules) == ""
    assert over_std_reason(15.34, 20, rules) == "15,34 LDM (zwykła naczepa 13,6)"
    assert over_std_reason(10, 25, rules) == "25 t (zwykła naczepa 24)"
    for text in ("2 rozładunki", "Uwaga 2x załadunek", "dwa miejsca rozładunku", "dodatkowy punkt w Lyonie", "2 Entladestellen", "drugi załadunek", "multi drop"):
        assert extra_stops_mention(text), text
    for text in ("", "załadunek 22.12 i rozładunek 23.12", "24 t rozładunek bokiem", "1 załadunek", "dostawa 2 palet"):
        assert not extra_stops_mention(text), text
    assert extra_points_reason(892, 490) == "w ofercie 892 km, z kodów ok. 490 km"
    assert extra_points_reason(130, 40) == ""                 # krótka trasa: mała różnica to szum
    assert extra_points_reason(1100, 1000) == "" and extra_points_reason(None, 500) == "" and extra_points_reason(900, None) == ""
