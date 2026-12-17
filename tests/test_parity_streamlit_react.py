"""Parytet Symulatora: te same oferty, te same ustawienia i ten sam geokoder przechodzą przez PRAWDZIWY Streamlit (``streamlit.testing.AppTest`` w osobnym procesie)
i przez usługę Symulatora w React (``SimService`` = to, co woła API). Porównujemy to, co widzi użytkownik: kwalifikację zleceń (cena użyta, rodzaj ceny, powód
wykluczenia, zysk pojedynczego zlecenia) oraz rankingi wariantów LTL i FTL (skład i kolejność, zysk, przychód, koszty, dystans, czas).
Dane: przykład z aplikacji, prawdziwa kopia z Timocom (85 ofert) i karty z Trans.eu."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from ltl import sim_service  # noqa: E402
from ltl.sample import SAMPLE_TEXT  # noqa: E402
from ltl.sim_service import SimService  # noqa: E402
from ltl.storage import Store  # noqa: E402
from parity_geo import DeterministicGeo  # noqa: E402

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


def _run_streamlit(db: Path, text: str, tmp: Path, extras: dict | None = None) -> dict:
    src, out, ex = tmp / "oferty.txt", tmp / "streamlit.json", tmp / "extras.json"
    src.write_text(text, encoding="utf-8")
    ex.write_text(json.dumps(extras or {}, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "parity_runner.py"), str(db), str(src), str(out), str(ex)], capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(out.read_text(encoding="utf-8"))


def _close(a, b, tol: float) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) <= tol)


FEATURE_CASES = [(src, f) for src in ("przyklad", "timocom_85") for f in FEATURES]


@pytest.mark.parametrize("name,variant", CASES + FEATURE_CASES, ids=[f"{a}-{b}" for a, b in CASES + FEATURE_CASES])
def test_streamlit_and_react_give_the_same_results(name, variant, tmp_path, monkeypatch):
    text = SAMPLE_TEXT if SOURCES[name] is None else (ROOT / "tests" / "data" / SOURCES[name]).read_text(encoding="utf-8")
    db = tmp_path / "t.db"
    monkeypatch.setattr(sim_service, "Geocoder", DeterministicGeo)
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "geo.json"))
    svc = SimService(Store(str(db)))
    extras = FEATURES.get(variant, {})
    changes = {"s_provider": "Brak (linie proste)", "s_win": False, **SETTINGS.get(variant, {})}      # wspólne ustawienia: trasy liniami prostymi, bez okien czasowych (poza wariantem)
    svc.save_settings(None, changes)
    origin = {"country": changes["origin_country"], "postal": changes["origin_postal"]} if "origin_postal" in changes else None

    st = _run_streamlit(db, text, tmp_path, extras)                                                    # Streamlit czyta te same ustawienia z tej samej bazy
    assert not st["exceptions"], st["exceptions"]

    parsed = svc.parse(None, text, [], False, False)
    analysis = svc.analyze(None, parsed["orders"], online=False)
    found = svc.search(analysis["analysis_id"], origin=origin, **_react_extras(extras)) if analysis["analysis_id"] else {"ltl": {"variants": []}, "ftl": {"variants": []}}

    # 1) kwalifikacja zleceń: te same zlecenia i to samo rozstrzygnięcie dla każdego
    react = {o["id"]: o for o in analysis["orders"]}
    classic = {r["id"]: r for r in st["details"]}
    assert set(react) == set(classic), (sorted(set(react) ^ set(classic))[:10])
    for oid, r in classic.items():
        o = react[oid]
        assert (r["price_kind"] or "") == (o.get("price_kind") or ""), oid
        assert (r["exclusion"] or "") == (o.get("exclusion") or ""), oid
        # świadoma różnica: React traktuje dane z przeglądarki jak niezaufane i obcina absurdy (waga do 200 t, LDM do 100) - Streamlit ich nie obcina
        caps = {"weight_t": 200.0, "ldm": 100.0}
        for sk, tol in (("price_used_eur", 0.5), ("profit_single_eur", 1.0), ("ldm", 0.011), ("weight_t", 0.011)):
            want = r[sk] if sk not in caps or r[sk] is None else min(r[sk], caps[sk])
            assert _close(want, o.get(sk), tol), (oid, sk, r[sk], o.get(sk))

    # (kontrola, że dodatki naprawdę weszły do Streamlita - inaczej zgodność byłaby pusta: obie strony zignorowałyby je tak samo)
    classic_all = [r["Zlecenia"] for kind in ("ltl", "ftl") for r in (st["rankings"][kind] or [])]
    if extras.get("owned") and classic_all:
        assert all("O1" in z for z in classic_all), classic_all[:3]                     # posiadane jedzie w każdym wariancie
    if extras.get("fixed") and classic_all:
        assert all("T7" in z for z in classic_all), classic_all[:3]                     # zafixowane jest obowiązkowe
    if extras.get("manual") and name == "przyklad":                                     # (w kopii z Timocom nie ma tych numerów zleceń - wariant się nie ułoży po obu stronach)
        assert any(z.startswith("✏️") for z in classic_all), classic_all[:3]            # ręczny wariant jest w rankingu ze znacznikiem
    if extras.get("wp") and any(r.get("Ładunek LDM") for r in extras["wp"]) and classic_all:
        assert all(any(t.startswith("P") for t in z.replace("✏️ ", "").split(" + ")) for z in classic_all), classic_all[:3]      # własny ładunek (P…) jedzie w każdym wariancie

    # 2) rankingi: ten sam skład i ta sama kolejność, te same liczby (zakładka bez wariantów po obu stronach pusta)
    for kind in ("ltl", "ftl"):
        frame, variants = st["rankings"][kind] or [], found[kind]["variants"]
        classic_keys = [r["Zlecenia"].replace("✏️ ", "") for r in frame]
        react_keys = [" + ".join(v["order_ids"]) for v in variants]
        assert react_keys == classic_keys, (kind, react_keys, classic_keys)
        for r, v in zip(frame, variants):
            ctx = (kind, r["Zlecenia"])
            assert _close(r["Zysk (EUR)"], v["profit"], 1.0), (*ctx, "zysk", r["Zysk (EUR)"], v["profit"])
            assert _close(r["Przychód (EUR)"], v["revenue"], 1.0), (*ctx, "przychód")
            assert _close(r["Koszty (EUR)"], v["cost"], 1.0), (*ctx, "koszty")
            assert _close(r["Dystans (km)"], v["km"], 1.0), (*ctx, "km")
            assert _close(r["Czas (dni)"], v["days"], 0.06), (*ctx, "dni", r["Czas (dni)"], v["days"])
