"""Wzorzec wyników Symulatora (``SimService`` = to, co woła API): te same oferty, ustawienia i geokoder (``tests/parity_geo.py``) co dawniej w porównaniu ze starym Symulatorem w Streamlicie
(usuniętym; wzorzec zapisano z chwili, gdy oba interfejsy dawały te same wyniki). Pilnuje kwalifikacji zleceń (cena użyta, rodzaj ceny, powód wykluczenia, zysk pojedynczego zlecenia) i rankingów
LTL / FTL (skład, kolejność, zysk, przychód, koszty, dystans, czas). Dane: przykład z aplikacji, prawdziwa kopia z Timocom (85 ofert) i karty z Trans.eu; 24 przypadki: dane x ustawienia x funkcje.
Świadoma zmiana wyników (np. nowa reguła kosztów) = odśwież wzorzec: ``UPDATE_GOLDEN=1 python -m pytest tests/test_sim_golden.py`` i sprawdź różnice w ``git diff tests/data/sim_golden.json``."""
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from ltl import sim_service  # noqa: E402
from ltl.sample import SAMPLE_TEXT  # noqa: E402
from ltl.sim_service import SimService  # noqa: E402
from ltl.storage import Store  # noqa: E402
from parity_geo import DeterministicGeo  # noqa: E402

GOLDEN = ROOT / "tests" / "data" / "sim_golden.json"
SOURCES = {"przyklad": None, "timocom_85": "timocom_wklejka_85.txt", "trans_karty": "trans_cards.txt"}
# warianty ustawień: każdy sprawdza inną gałąź logiki (okna czasowe, ceny szacunkowe, duplikaty, punkt startu, limity wariantu)
SETTINGS = {"domyslne": {}, "okna_czasowe": {"s_win": True}, "bez_szacunkow": {"s_est": False}, "duplikaty_mocne": {"s_dlevel": "Mocny"},
            "start_z_bazy": {"origin_country": "PL", "origin_postal": "62-800"}, "maks_3_zlecenia": {"s_maxord": 3, "s_topn": 5, "s_ncheck": 10},
            "tanie_oferty_szacowane": {"s_minprice": 800.0}, "bez_przeliczania_t_ldm": {"s_tpl": 0.0}}
POINT = {"Kraj": "DE", "Kod pocztowy": "60311", "Opis": "magazyn"}
POINT_CARGO = {"Kraj": "FR", "Kod pocztowy": "69001", "Opis": "odbiór własny", "Ładunek LDM": 2.0, "Ładunek (t)": 1.5, "Cena (EUR)": 400.0, "Zrzut: kraj": "DE", "Zrzut: kod": "20095"}
OWNED = {"Zleceniodawca": "Nasz klient", "Kraj zał.": "FR", "Kod zał.": "75001", "Miejscowość zał.": "Paryż", "Kraj rozł.": "GB", "Kod rozł.": "M1 1AA", "LDM": 4.0, "Waga (t)": 6.0, "Cena (EUR)": 1300.0}
FEATURES = {"punkt_dodatkowy": {"wp": [POINT]}, "punkt_z_ladunkiem": {"wp": [POINT_CARGO]}, "zlecenie_posiadane": {"owned": [OWNED]},
            "punkty_i_posiadane": {"wp": [POINT, POINT_CARGO], "owned": [OWNED]}, "zafixowane": {"fixed": ["T7"]}, "reczny_wariant": {"manual": [{"kind": "ltl", "ids": ["T7", "T5"]}]}}


def _react_extras(extras: dict) -> dict:
    """Te same dane w nazwach pól API React (``search(points=, owned=, fixed=, manual=)``)."""
    pt = lambda r: {"country": r["Kraj"], "postal": r["Kod pocztowy"], "desc": r.get("Opis", ""), "ldm": r.get("Ładunek LDM"), "weight": r.get("Ładunek (t)"), "price": r.get("Cena (EUR)"),
                    "date": "", "drop_country": r.get("Zrzut: kraj", ""), "drop_postal": r.get("Zrzut: kod", ""), "drop_desc": ""}
    ow = lambda r: {"client": r["Zleceniodawca"], "country": r["Kraj zał."], "postal": r["Kod zał."], "city": r["Miejscowość zał."], "drop_country": r["Kraj rozł."], "drop_postal": r["Kod rozł."],
                    "drop_city": "", "ldm": r["LDM"], "weight": r["Waga (t)"], "price": r["Cena (EUR)"], "date": "", "unload_date": ""}
    return {"points": [pt(r) for r in extras.get("wp", [])], "owned": [ow(r) for r in extras.get("owned", [])], "fixed": extras.get("fixed") or None, "manual": extras.get("manual") or None}


CASES = [(src, "domyslne") for src in SOURCES] + [("timocom_85", k) for k in SETTINGS if k != "domyslne"] + [("trans_karty", "okna_czasowe"), ("przyklad", "start_z_bazy")]



FEATURE_CASES = [(src, f) for src in ("przyklad", "timocom_85") for f in FEATURES]
ALL_CASES = CASES + FEATURE_CASES


def _num(x):
    return None if x is None else round(float(x), 2)


def snapshot(name: str, variant: str, tmp_path, monkeypatch) -> dict:
    text = SAMPLE_TEXT if SOURCES[name] is None else (ROOT / "tests" / "data" / SOURCES[name]).read_text(encoding="utf-8")
    monkeypatch.setattr(sim_service, "Geocoder", DeterministicGeo)
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "geo.json"))
    monkeypatch.setattr(SimService, "today", staticmethod(lambda: date(2026, 12, 1)))      # wynik nie zależy od dnia uruchomienia (filtr minionej daty załadunku)
    svc = SimService(Store(str(tmp_path / "t.db")))
    extras = FEATURES.get(variant, {})
    changes = {"s_provider": "Brak (linie proste)", "s_win": False, **SETTINGS.get(variant, {})}      # wspólne ustawienia: trasy liniami prostymi, bez okien czasowych (poza wariantem)
    svc.save_settings(None, changes)
    origin = {"country": changes["origin_country"], "postal": changes["origin_postal"]} if "origin_postal" in changes else None
    parsed = svc.parse(None, text, [], False, False)
    analysis = svc.analyze(None, parsed["orders"], online=False)
    found = svc.search(analysis["analysis_id"], origin=origin, **_react_extras(extras)) if analysis["analysis_id"] else {"ltl": {"variants": []}, "ftl": {"variants": []}}
    return {
        "orders": {o["id"]: [o.get("price_kind") or "", o.get("exclusion") or "", _num(o.get("price_used_eur")), _num(o.get("profit_single_eur")), _num(o.get("ldm")), _num(o.get("weight_t"))]
                   for o in analysis["orders"]},
        "rankings": {k: [[" + ".join(v["order_ids"]), _num(v["profit"]), _num(v["revenue"]), _num(v["cost"]), _num(v["km"]), _num(v["days"])] for v in found[k]["variants"]] for k in ("ltl", "ftl")}}


def _react_extras(extras: dict) -> dict:
    """Te same dane w nazwach pól API React (``search(points=, owned=, fixed=, manual=)``)."""
    pt = lambda r: {"country": r["Kraj"], "postal": r["Kod pocztowy"], "desc": r.get("Opis", ""), "ldm": r.get("Ładunek LDM"), "weight": r.get("Ładunek (t)"), "price": r.get("Cena (EUR)"),
                    "date": "", "drop_country": r.get("Zrzut: kraj", ""), "drop_postal": r.get("Zrzut: kod", ""), "drop_desc": ""}
    ow = lambda r: {"client": r["Zleceniodawca"], "country": r["Kraj zał."], "postal": r["Kod zał."], "city": r["Miejscowość zał."], "drop_country": r["Kraj rozł."], "drop_postal": r["Kod rozł."],
                    "drop_city": "", "ldm": r["LDM"], "weight": r["Waga (t)"], "price": r["Cena (EUR)"], "date": "", "unload_date": ""}
    return {"points": [pt(r) for r in extras.get("wp", [])], "owned": [ow(r) for r in extras.get("owned", [])], "fixed": extras.get("fixed") or None, "manual": extras.get("manual") or None}



def _close(a, b, tol: float) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) <= tol)


@pytest.mark.parametrize("name,variant", ALL_CASES, ids=[f"{a}-{b}" for a, b in ALL_CASES])
def test_simulator_results_match_the_golden_snapshot(name, variant, tmp_path, monkeypatch):
    got = snapshot(name, variant, tmp_path, monkeypatch)
    key = f"{name}|{variant}"
    if os.environ.get("UPDATE_GOLDEN"):
        data = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        data[key] = got
        GOLDEN.write_text(json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=0), encoding="utf-8")
        return
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))[key]
    assert set(got["orders"]) == set(want["orders"]), sorted(set(got["orders"]) ^ set(want["orders"]))[:10]
    for oid, w in want["orders"].items():
        g = got["orders"][oid]
        assert g[:2] == w[:2], (oid, g, w)                                                         # rodzaj ceny i powód wykluczenia
        for i, tol in ((2, 0.5), (3, 1.0), (4, 0.011), (5, 0.011)):
            assert _close(g[i], w[i], tol), (oid, i, g, w)
    for kind in ("ltl", "ftl"):
        g, w = got["rankings"][kind], want["rankings"][kind]
        assert [r[0] for r in g] == [r[0] for r in w], (kind, [r[0] for r in g], [r[0] for r in w])        # skład i kolejność
        for rg, rw in zip(g, w):
            for i, tol in ((1, 1.0), (2, 1.0), (3, 1.0), (4, 1.0), (5, 0.06)):
                assert _close(rg[i], rw[i], tol), (kind, rg[0], i, rg, rw)
