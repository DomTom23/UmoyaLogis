import pandas as pd

from ltl.costs import CostParams, operating_cost, trip_time
from ltl.geo import Geocoder, add_coordinates
from ltl.optimizer import OptimizerParams, find_best_combinations
from ltl.parsers import parse_number, parse_location, parse_orders

TIMOCOM_TAB = (
    "FR 77140 Nemours\tGB G1 1 Glasgow\t12.03.2026\t24,0\t13,60\t1450 km\t1 850 EUR\n"
    "DE 80331 München\tPL 00-001 Warszawa\t13.03.\t5,5\t\t1300 km\t\n"
)
TRANSEU = """IT 44027 Migliaro
12.03.2026 08:00 - 12.03.2026 18:00
DE 80331 München
14.03.2026 08:00
24 t · Plandeka
1250 km
1 200 EUR

PL 00-001 Warszawa
15.03.2026
PL 50-001 Wrocław
16.03.2026
12,5 t · Firanka
300 km
Do negocjacji
"""


def test_numbers():
    assert parse_number("1 200") == 1200
    assert parse_number("13,60") == 13.6
    assert parse_number("1.200,50") == 1200.5
    assert parse_number("1,200.50") == 1200.5
    assert parse_number("1.200") == 1200


def test_location():
    assert parse_location("FR 77140") == ("FR", "77140", "")
    assert parse_location("GB G1 1") == ("GB", "G1 1", "")
    assert parse_location("IT 44027 Migliaro") == ("IT", "44027", "Migliaro")
    assert parse_location("EUR 1200") is None


def test_timocom():
    df = parse_orders(TIMOCOM_TAB, "Timocom")
    assert len(df) == 2
    a, b = df.iloc[0], df.iloc[1]
    assert (a.start_country, a.start_postal, a.end_country, a.end_postal) == ("FR", "77140", "GB", "G1 1")
    assert (a.weight_t, a.ldm, a.distance_km, a.price_eur) == (24.0, 13.6, 1450, 1850)
    assert str(a.load_date) == "2026-03-12"
    assert b.status == "Do negocjacji" and pd.isna(b.price_eur)
    assert b.weight_t == 5.5 and "LDM" in b.defaults_used and 0 < b.ldm < 13.6


def test_transeu():
    df = parse_orders(TRANSEU, "Trans.eu")
    assert len(df) == 2
    a, b = df.iloc[0], df.iloc[1]
    assert (a.start_postal, a.end_postal, a.weight_t, a.distance_km, a.price_eur) == ("44027", "80331", 24, 1250, 1200)
    assert str(a.load_date) == "2026-03-12" and str(a.unload_date) == "2026-03-14"
    assert b.status == "Do negocjacji" and b.weight_t == 12.5


def test_auto_detect():
    assert parse_orders(TRANSEU).source.iloc[0] == "Trans.eu"
    assert parse_orders(TIMOCOM_TAB).source.iloc[0] == "Timocom"


def test_costs():
    p = CostParams()
    t = trip_time(585, 2, p)  # 9 h jazdy + 2 h postoju -> 2 dni
    assert t["days"] == 2
    c = operating_cost(1000, 2, p)
    assert abs(c["fuel"] - 1000 * 0.27 * 1.70) < 1e-6 and abs(c["tolls"] - 200) < 1e-6
    assert trip_time(65 * 120, 2, p)["days"] > trip_time(65 * 56, 2, p)["days"] + 6  # tygodniowy odpoczynek


import pytest
import ltl.routing as _rt


@pytest.fixture(autouse=True)
def _clear_route_cache():
    _rt._LEG_CACHE.clear()
    _rt._NO_EXCLUDE.clear()


def _orders(rows):
    df = pd.DataFrame(rows, columns=["id", "slat", "slon", "elat", "elon", "ldm", "weight_t", "price_eur"])
    df = df.rename(columns={"slat": "start_lat", "slon": "start_lon", "elat": "end_lat", "elon": "end_lon"})
    df["load_date"] = None
    for c in ("start_country", "end_country"):
        df[c] = "XX"
    for c in ("start_postal", "end_postal", "start_city", "end_city"):
        df[c] = ""
    return df


def test_optimizer_combines_and_respects_capacity():
    # Berlin -> Paryż; Poznań (blisko Berlina) -> Lyon (blisko trasy); trzecie daleko (Madryt->Lizbona)
    rows = [
        ("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500),
        ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500),
        ("C", 40.4, -3.7, 38.7, -9.1, 6.0, 10, 1500),
    ]
    v, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=800))
    assert v and set(v[0].order_ids) == {"A", "B"}
    assert all("C" not in x.order_ids for x in v)
    # nie mieści się razem (14 LDM > 13.6), ale można rozdzielić kolejnością A+ A- B+ B-
    rows[0] = ("A", 52.5, 13.4, 48.9, 2.35, 8.0, 10, 1500)
    rows[1] = ("B", 48.9, 2.35, 45.7, 4.8, 8.0, 10, 1500)
    v, _ = find_best_combinations(_orders(rows[:2]), CostParams(), OptimizerParams(max_detour_km=800))
    assert v and [s.kind for s in v[0].stops] == ["L", "U", "L", "U"]
    # za mały limit odchylenia -> brak wariantów
    v, _ = find_best_combinations(_orders(rows[:2]), CostParams(), OptimizerParams(max_detour_km=10))
    assert [x for x in v if x.detour_km > 10] == []


def test_geocoder_offline_fallback():
    g = Geocoder(online=False, cache_path=None)
    df = add_coordinates(parse_orders(TRANSEU, "Trans.eu"), g)
    assert df.start_lat.notna().all() and not df.geo_precise.any()


def test_parser_variants():
    # kolumny rozdzielone spacjami, kraj-kod bez spacji, waga w kg, cena z symbolem €
    spaced = "FR77140 Nemours   GB G1 1 Glasgow   12.03.2026   24000 kg   13,6 ldm   1.450 km   € 1.850\n"
    df = parse_orders(spaced)
    r = df.iloc[0]
    assert (r.start_postal, r.end_postal, r.weight_t, r.ldm, r.distance_km, r.price_eur) == ("77140", "G1 1", 24.0, 13.6, 1450, 1850)
    # obie lokalizacje w jednej komórce, stare oznaczenia krajów, kody wieloczłonowe
    one = "D-80331 München → NL 1234 AB Utrecht | 10 t | 5,0 m | 900 km | 700 EUR"
    r = parse_orders(one).iloc[0]
    assert (r.start_country, r.start_postal, r.start_city) == ("DE", "80331", "München")
    assert (r.end_country, r.end_postal, r.end_city) == ("NL", "1234 AB", "Utrecht")
    assert (r.weight_t, r.ldm, r.distance_km, r.price_eur) == (10, 5.0, 900, 700)
    # liczby bez jednostek w kolumnach (waga, LDM, dystans, cena)
    bare = "PT 1000-001 Lisboa\tES 28001 Madrid\t14.03.\t12\t6\t640\t520\n"
    r = parse_orders(bare).iloc[0]
    assert (r.start_postal, r.weight_t, r.ldm, r.distance_km, r.price_eur) == ("1000-001", 12, 6, 640, 520)
    assert str(r.load_date).endswith("-03-14")


def test_parser_many_blocks_and_noise():
    text = "Oferty (3)\nSortuj: cena\n" + TRANSEU + "\nStrona 1 z 2\n"
    df = parse_orders(text)
    assert list(df.start_postal) == ["44027", "00-001"]
    assert df.iloc[0].price_eur == 1200


# ------------------------------------------------------------ routing / edycja trasy
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import fake_valhalla
from ltl.route_edit import Via, apply_edit, build_points, evaluate_route, route_for_variant
from ltl.routing import TruckProfile, compute_route, decode_polyline, encode_polyline


def _variant():
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    v, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=800))
    return v[0]


def test_polyline_roundtrip():
    pts = [(52.5, 13.4), (48.9, 2.35), (-33.86, 151.2)]
    out = decode_polyline(encode_polyline(pts))
    assert all(abs(a - c) < 1e-6 and abs(b - d) < 1e-6 for (a, b), (c, d) in zip(pts, out))


def test_truck_route_and_costs_with_vias():
    srv, url = fake_valhalla.start()
    v = _variant()
    fake_valhalla.REQUESTS.clear()
    truck = TruckProfile(gross_weight_t=40, height_m=4.0)
    r0 = route_for_variant(v, [], truck, "valhalla", "", url, 65)
    assert r0.is_real and len(r0.legs) == len(v.stops) - 1
    req = fake_valhalla.REQUESTS[-1]
    assert req["costing"] == "truck" and req["costing_options"]["truck"]["weight"] == 40
    assert len(fake_valhalla.REQUESTS) == len(v.stops) - 1  # jedno zapytanie na odcinek
    assert [p["type"] for p in req["locations"]] == ["break", "break"]
    e0 = evaluate_route(v, r0, CostParams())
    assert abs(e0["loaded_km"] + e0["empty_km"] - r0.km) < 1e-6
    # przeciągnięcie fragmentu odcinka 0 -> punkt via, trasa dłuższa, koszty przeliczone
    mid = r0.legs[0].shape[len(r0.legs[0].shape) // 2]
    vias = apply_edit([], {"action": "add_via", "leg": 0, "lat": mid[0] + 3, "lon": mid[1] + 3}, r0)
    r1 = route_for_variant(v, vias, truck, "valhalla", "", url, 65)
    types = [p["type"] for p in fake_valhalla.REQUESTS[-1]["locations"]]  # reszta odcinków z cache
    assert types == ["break", "through", "break"]
    e1 = evaluate_route(v, r1, CostParams())
    assert r1.km > r0.km and e1["total"] > e0["total"] and e1["profit"] < e0["profit"]
    # przesunięcie i usunięcie
    moved = apply_edit(vias, {"action": "move_via", "id": vias[0].id, "lat": mid[0], "lon": mid[1]}, r1)
    assert (moved[0].lat, moved[0].lon) == mid
    assert apply_edit(moved, {"action": "remove_via", "id": moved[0].id}, r1) == []
    srv.shutdown()


def test_routing_fallback_when_unreachable():
    v = _variant()
    r = route_for_variant(v, [], TruckProfile(), "valhalla", "", "http://127.0.0.1:9", 65)
    assert not r.is_real and r.error and r.km > 0 and len(r.legs) == len(v.stops) - 1


def test_via_order_follows_leg_shape():
    v = _variant()
    r = compute_route(build_points(v, []), TruckProfile(), "none")
    shape = r.legs[0].shape
    a, b = shape[-1], shape[0]
    p1 = ((a[0] * 3 + b[0]) / 4 + 1, (a[1] * 3 + b[1]) / 4)
    p2 = ((a[0] + b[0] * 3) / 4 + 1, (a[1] + b[1] * 3) / 4)
    vias = apply_edit([], {"action": "add_via", "leg": 0, "lat": p1[0], "lon": p1[1]}, r)
    vias = apply_edit(vias, {"action": "add_via", "leg": 0, "lat": p2[0], "lon": p2[1]}, r)
    assert (vias[0].lat, vias[1].lat) == (p2[0], p1[0])  # p2 jest bliżej początku odcinka


def test_timocom_vertical_copy():
    """Kopia z Timocom: każde pole w osobnej linii (kraj / kod / miasto / data / ...)."""
    text = (pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text()
    df = parse_orders(text)
    assert len(df) == 9 and set(df.source) == {"Timocom"}
    a = df.iloc[0]
    assert (a.start_country, a.start_postal, a.start_city) == ("FR", "77140", "Nemours")
    assert (a.end_country, a.end_postal, a.end_city) == ("GB", "G1 1", "Glasgow")
    assert (a.weight_t, a.ldm, a.distance_km, a.price_eur) == (22, 13.6, 1176, 2500)
    assert (str(a.load_date)[5:], str(a.unload_date)[5:]) == ("10-07", "10-09")
    assert df.iloc[1].end_postal == "LS25 2"
    r = df.iloc[2]
    assert (r.weight_t, r.ldm, r.distance_km, r.price_eur) == (1.7, 6.7, 649, 1900)
    assert df.iloc[3].status == "Do negocjacji" and df.iloc[3].distance_km == 645
    assert df.iloc[4].end_postal == "LU71" and df.iloc[4].price_eur == 1500
    assert (df.iloc[5].weight_t, df.iloc[5].price_eur, df.iloc[5].distance_km) == (23.9, 1460, 547)
    assert (df.iloc[6].weight_t, df.iloc[6].ldm, df.iloc[6].price_eur) == (0.05, 0.5, 600)
    assert df.iloc[8].end_postal == "MK42 7AA" and df.iloc[8].status == "Do negocjacji"


# ------------------------------------------------------------ elastyczne wczytywanie
import io
from ltl.ingest import clean_edited, parse_sources, read_uploaded


def test_ingest_csv_xlsx_and_encodings():
    csv_semicolon = "start;cel;data;t;ldm;km;cena\nFR 77140 Nemours;GB G1 1 Glasgow;12.03.2026;22,0;13,6;1176;2500,00 EUR\n"
    df = parse_sources([read_uploaded("o.csv", csv_semicolon.encode("cp1250"))])
    assert len(df) == 1 and df.iloc[0].price_eur == 2500 and df.iloc[0].end_postal == "G1 1"
    book = pd.DataFrame([["FR 77140 Nemours", "GB G1 1 Glasgow", "12.03.2026", "22,0", "13,6", "1176", "2500,00 EUR"]])
    buf = io.BytesIO()
    book.to_excel(buf, index=False, header=False)
    df = parse_sources([read_uploaded("o.xlsx", buf.getvalue())])
    assert len(df) == 1 and df.iloc[0].distance_km == 1176


def test_parse_sources_merges_formats_and_renumbers():
    df = parse_sources([TIMOCOM_TAB, "", TRANSEU])
    assert len(df) == 4 and df.id.is_unique and set(df.source) == {"Timocom", "Trans.eu"}


def test_clean_edited_recomputes_status_and_drops_blank():
    df = parse_sources([TIMOCOM_TAB])
    df.loc[1, "price_eur"] = 900.0          # uzupełniona ręcznie cena
    df.loc[len(df)] = [None] * len(df.columns)  # pusty wiersz dodany w edytorze
    out = clean_edited(df)
    assert len(out) == 2 and list(out.status) == ["OK", "OK"] and out.id.is_unique


def test_valhalla_per_leg_requests_and_split_over_limit():
    srv, url = fake_valhalla.start()
    from ltl.routing import route_valhalla
    # trasa łącznie > 1500 km, ale każdy odcinek < 1500 km: osobne zapytania, brak błędu
    pts = [{"lat": 52.5, "lon": 13.4}, {"lat": 48.9, "lon": 2.35}, {"lat": 45.7, "lon": 4.8}, {"lat": 41.4, "lon": 2.2}]
    fake_valhalla.REQUESTS.clear()
    r = route_valhalla(pts, TruckProfile(), url)
    assert r.is_real and len(r.legs) == 3 and len(fake_valhalla.REQUESTS) == 3 and r.km > 1500
    # pojedynczy odcinek > 1500 km: dzielony na połowy (Lizbona - Warszawa ~ 2800 km)
    far = [{"lat": 38.7, "lon": -9.1}, {"lat": 52.2, "lon": 21.0}]
    r = route_valhalla(far, TruckProfile(), url)
    assert r.is_real and len(r.legs) == 1 and r.km > 3000 and r.straight_legs == []
    # odcinek niemożliwy do podzielenia (>1500 km nawet po 3 podziałach nie dotyczy; tu serwer zawsze odrzuca)
    srv.shutdown()


def test_partial_route_falls_back_per_leg():
    from ltl.routing import route_valhalla, RoutingHTTPError
    import ltl.routing as rt
    orig = rt._valhalla_request

    def flaky(group, truck, base_url, *a):
        if group[0]["lat"] > 60:
            raise RoutingHTTPError("HTTP 400: brak drogi")
        return orig(group, truck, base_url, *a)

    srv, url = fake_valhalla.start()
    rt._valhalla_request = flaky
    try:
        pts = [{"lat": 52.5, "lon": 13.4}, {"lat": 48.9, "lon": 2.35}, {"lat": 61.0, "lon": 2.0}, {"lat": 61.5, "lon": 3.0}]
        r = route_valhalla(pts, TruckProfile(), url)
        assert r.has_real and not r.is_real and r.straight_legs == [2] and len(r.legs) == 3
    finally:
        rt._valhalla_request = orig
        srv.shutdown()


def test_no_order_limit_fills_trailer():
    # 9 małych zleceń (2 LDM / 2 t) na tej samej trasie Berlin->Paryż; limity zestawu są ustawieniem
    rows = [(f"S{i}", 52.5 + i * 0.02, 13.4, 48.9 + i * 0.02, 2.35, 2.0, 2.0, 300) for i in range(9)]
    old, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=300, hard_cap_orders=8, max_ldm=13.6, max_weight_t=24.0))
    assert old and len(old[0].order_ids) == 6 and abs(old[0].peak_ldm - 12.0) < 1e-6                 # naczepa 13,6 LDM / 24 t: 6 zleceń (12 LDM)
    v, st = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=300, hard_cap_orders=8, top_n=40))
    assert max(len(x.order_ids) for x in v) == 7                                                      # domyślnie 15,6 LDM / 26 t: 7 x 2 LDM = 14 mieści się, 8 x 2 = 16 już nie
    assert all(x.peak_ldm <= 15.6 + 1e-9 and x.peak_weight_t <= 26 + 1e-9 for x in v)
    v4, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=300, hard_cap_orders=4))
    assert max(len(x.order_ids) for x in v4) == 4


def test_weight_limit_binds_before_ldm():
    rows = [(f"H{i}", 52.5 + i * 0.02, 13.4, 48.9 + i * 0.02, 2.35, 1.0, 10.0, 400) for i in range(6)]
    v, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=300))
    assert len(v[0].order_ids) == 2 and v[0].peak_weight_t == 20.0   # 3x10 t > 24 t


# ------------------------------------------------------------ Szwajcaria, przeprawy, tunele, ranking po drogach
from ltl.crossings import detect_crossings
from ltl.ranking import rank_by_real_routes, ranked_to_frame
from ltl.regions import shape_in_switzerland
from ltl.routing import Leg, RouteOptions, RouteResult, route_valhalla


def test_switzerland_avoided_with_detour_and_flagged_when_unavoidable():
    srv, url = fake_valhalla.start()
    paris, milan = {"lat": 48.86, "lon": 2.35}, {"lat": 45.46, "lon": 9.19}
    through_ch = route_valhalla([paris, milan], TruckProfile(), url, 65, RouteOptions(avoid_switzerland=False))
    assert shape_in_switzerland(through_ch.legs[0].shape)              # prosta linia Paryż-Mediolan idzie przez CH
    avoided = route_valhalla([paris, milan], TruckProfile(), url, 65, RouteOptions(avoid_switzerland=True))
    assert avoided.is_real and not shape_in_switzerland(avoided.legs[0].shape) and avoided.switzerland_legs == []
    assert avoided.km >= through_ch.km
    # załadunek i rozładunek w Szwajcarii są dozwolone: bez ostrzeżenia
    bern, zurich = {"lat": 46.95, "lon": 7.45}, {"lat": 47.38, "lon": 8.54}
    r = route_valhalla([bern, zurich], TruckProfile(), url, 65, RouteOptions())
    assert r.switzerland_legs == [] and not any(c.kind == "switzerland" for c in detect_crossings(r))
    r = route_valhalla([paris, bern], TruckProfile(), url, 65, RouteOptions())     # rozładunek w CH
    assert r.switzerland_legs == [] and not any(c.kind == "switzerland" for c in detect_crossings(r))
    # tranzyt bez możliwości objazdu -> ostrzeżenie
    _rt.detour_candidates = lambda *a, **k: []
    try:
        _rt._LEG_CACHE.clear()
        r = route_valhalla([paris, milan], TruckProfile(), url, 65, RouteOptions())
        assert r.switzerland_legs == [0] and any(c.kind == "switzerland" for c in detect_crossings(r))
    finally:
        import importlib
        _rt.detour_candidates = importlib.import_module("ltl.regions").detour_candidates
    srv.shutdown()


def _leg(points, maneuvers=()):
    import numpy as np
    pts = np.asarray(points, float)   # zagęszczenie jak w prawdziwej linii trasy (punkty co ~0.5 km)
    if not maneuvers or maneuvers[0].get("type") != 28:
        dense = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            n = max(2, int(np.hypot(*(b - a)) * 111 / 0.5))
            dense += [a + (b - a) * t for t in np.linspace(0, 1, n)[1:]]
        points = [tuple(p) for p in dense]
    return Leg(shape=points, km=100, hours=1, maneuvers=list(maneuvers))


def test_detect_channel_ferry_tunnel_and_alpine_tunnels():
    ferry = _leg([(50.9, 1.8), (50.967, 1.853), (51.127, 1.333), (51.2, 1.2)], [
        {"type": 28, "names": [], "instruction": "Take the ferry", "begin": (50.967, 1.853), "end": (50.967, 1.853)},
        {"type": 29, "names": [], "instruction": "", "begin": (51.127, 1.333), "end": (51.127, 1.333)}])
    c = detect_crossings(RouteResult(legs=[ferry], is_real=True))
    assert [(x.kind, x.name) for x in c] == [("channel_ferry", "prom Calais–Dover")]
    tunnel = _leg([(50.92, 1.80), (50.93, 1.81), (51.09, 1.13), (51.1, 1.1)])
    assert [x.kind for x in detect_crossings(RouteResult(legs=[tunnel]))] == ["channel_tunnel"]
    alps = _leg([(45.9, 6.8), (45.8667, 6.90), (45.8, 7.0)])
    assert [x.name for x in detect_crossings(RouteResult(legs=[alps]))] == ["Tunel Mont Blanc (FR–IT)"]
    named = _leg([(47.5, 12.0), (47.6, 12.1)], [{"type": 8, "names": ["Tauerntunnel"], "instruction": "", "begin": (47.5, 12.0), "end": (47.6, 12.1)}])
    assert [x.kind for x in detect_crossings(RouteResult(legs=[named]))] == ["alpine_tunnel"]
    plain = _leg([(52.5, 13.4), (52.4, 13.0)])
    assert detect_crossings(RouteResult(legs=[plain])) == []


def test_crossing_fees_in_evaluation():
    v = _variant()
    ferry_route = RouteResult(legs=[_leg([(50.967, 1.853), (51.127, 1.333)], [
        {"type": 28, "names": [], "instruction": "", "begin": (50.967, 1.853), "end": (50.967, 1.853)},
        {"type": 29, "names": [], "instruction": "", "begin": (51.127, 1.333), "end": (51.127, 1.333)}])
        for _ in range(len(v.stops) - 1)], is_real=True)
    base = evaluate_route(v, ferry_route, CostParams())
    priced = evaluate_route(v, ferry_route, CostParams(channel_crossing_eur=250))
    assert priced["fees"] == 250 * len(priced["crossings"]) > 0
    assert abs((base["profit"] - priced["profit"]) - priced["fees"]) < 1e-6


def test_rank_by_real_routes_and_unavailable_routing():
    srv, url = fake_valhalla.start()
    rows = [(f"S{i}", 52.5 + i * 0.02, 13.4, 48.9 + i * 0.02, 2.35, 2.0, 2.0, 300) for i in range(6)]
    cands, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=300, top_n=8))
    fn = lambda v: route_for_variant(v, [], TruckProfile(), "valhalla", "", url, 65)
    ranked = rank_by_real_routes(cands, CostParams(), fn, top_n=3)
    assert len(ranked) == 3 and ranked[0].ev["profit"] >= ranked[1].ev["profit"] >= ranked[2].ev["profit"]
    frame = ranked_to_frame(ranked)
    assert {"Zapełnienie (LDM)", "Przeprawy i tunele", "Zysk (EUR)"} <= set(frame.columns)
    dead = lambda v: route_for_variant(v, [], TruckProfile(), "valhalla", "", "http://127.0.0.1:9", 65)
    assert rank_by_real_routes(cands, CostParams(), dead, top_n=3) is None
    srv.shutdown()


# ------------------------------------------------------------ baza danych
from ltl.storage import InvalidName, NameExists, Store


def test_store_orders_roundtrip_overwrite_delete(tmp_path):
    st = Store(tmp_path / "t.db")
    df = parse_sources([TIMOCOM_TAB, TRANSEU])
    assert st.save_orders("  Tydzień  42 ", df) == "Tydzień 42"
    out = st.load_orders("Tydzień 42")
    assert len(out) == len(df) and list(out.columns) == list(df.columns)
    assert list(out.id) == list(df.id) and list(out.start_postal) == list(df.start_postal)
    assert out.price_eur.fillna(-1).tolist() == df.price_eur.fillna(-1).tolist()
    assert str(out.load_date.iloc[0]) == str(df.load_date.iloc[0]) and out.status.tolist() == df.status.tolist()
    with pytest.raises(NameExists):
        st.save_orders("Tydzień 42", df)
    st.save_orders("Tydzień 42", df.head(1), overwrite=True)
    assert len(st.load_orders("Tydzień 42")) == 1 and st.list_tables("orders").n_rows.tolist() == [1]
    st.save_ranking("Tydzień 42", pd.DataFrame({"#": [1], "Zysk (EUR)": [500.0]}))   # ten sam napis, inny rodzaj
    assert st.load_ranking("Tydzień 42")["Zysk (EUR)"].tolist() == [500.0]
    assert st.delete("orders", "Tydzień 42") and not st.exists("orders", "Tydzień 42")
    assert st.exists("ranking", "Tydzień 42") and not st.delete("orders", "Tydzień 42")
    for bad in ("", "   ", "x" * 200):
        with pytest.raises(InvalidName):
            st.save_orders(bad, df)
    with pytest.raises(KeyError):
        st.load_orders("brak")


def test_store_persists_between_instances(tmp_path):
    Store(tmp_path / "p.db").save_orders("A", parse_sources([TIMOCOM_TAB]))
    assert len(Store(tmp_path / "p.db").load_orders("A")) == 2


# ------------------------------------------------------------ zleceniodawca, ceny szacunkowe, historia, czas pracy
from ltl.pricing import DEFAULT_RULES, apply_price_rules, frame_to_rules, rules_to_frame
from ltl.costs import trip_time


def test_client_extracted_from_vertical_and_row_formats():
    text = (pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text()
    df = parse_orders(text)
    assert df.client.tolist() == [
        "Optima Logistics Group S.A.", "Optima Logistics Group S.A.", "Jp Logistic sp. z o.o.",
        "MIT UNS SPEDITION GMBH", '"ADAR" sp. z o.o.', "LKW WALTER Internationale Transportorganisation AG",
        "Interlogis Poland sp. z o.o.", "Interlogis Poland sp. z o.o.", "Interlogis Poland sp. z o.o."]
    row = "FR 77140 Nemours\tGB G1 1 Glasgow\t07.10\t22,00\tPlandeka, Mega\t13,60\t1176\t-\t2500,00 EUR\tOptima Logistics Group S.A.\n"
    r = parse_orders(row).iloc[0]
    assert r.client == "Optima Logistics Group S.A." and r.price_eur == 2500 and r.distance_km == 1176
    # brak firmy i śmieci z paginacji nie są zleceniodawcą
    assert parse_orders(TRANSEU + "\nStrona 1 z 2\n").client.tolist() == ["", ""]


def test_short_route_estimates_tiers_boundaries_and_precedence():
    """Ładunki LTL do 300 km: 1-3,9 LDM = 300 EUR, 4-11,9 LDM = 500 EUR; dalej reguły krajów; każdy szacunek ma opis i nazwę reguły."""
    from ltl.pricing import ShortRule
    short = ShortRule()
    # (zał., rozł., LDM, dystans z oferty, cena z oferty)
    rows = [("DE", "FR", 2.5, 180, None), ("DE", "FR", 1.0, 300, None), ("DE", "FR", 3.9, 300, None), ("DE", "FR", 4.0, 250, None),
            ("DE", "FR", 11.9, 300, None), ("DE", "FR", 3.9, 301, None), ("DE", "FR", 0.9, 100, None), ("DE", "FR", 13.6, 100, None),
            ("DE", "FR", 2.0, 100, 1234.0), ("PL", "SE", 2.0, 150, None), ("DE", "FR", 2.5, None, None)]
    df = pd.DataFrame(rows, columns=["start_country", "end_country", "ldm", "distance_km", "price_eur"])
    out = apply_price_rules(df, DEFAULT_RULES, True, short)
    assert out.price_used_eur.fillna(-1).tolist() == [300, 300, 300, 500, 500, 780, -1, -1, 1234, 300, 500]
    assert out.price_kind.tolist() == ["szacunek"] * 6 + ["brak", "brak", "oferta", "szacunek", "szacunek"]
    # 3,9 LDM na 301 km: reguły krajów (Europa 200 EUR/LDM); 0,9 LDM: poza przedziałem reguły, a 180 EUR < minimum Europy; 13,6 LDM = FTL; oferta bez zmian
    assert "krótka trasa do 300 km" in out.price_rule.iloc[0] and "1–3,9 LDM" in out.price_rule.iloc[0] and "4–11,9 LDM" in out.price_rule.iloc[3]
    assert out.price_rule.iloc[5] == "Europa" and out.price_rule.iloc[8] == ""
    n0 = out.price_note.iloc[0]
    assert "trasa 180 km z oferty" in n0 and "limit 300 km" in n0 and "2,5 LDM" in n0 and "przedział 1–3,9 LDM" in n0 and "300 EUR" in n0
    assert "200 EUR/LDM" in out.price_note.iloc[5] and "zał. DE → rozł. FR" in out.price_note.iloc[5] and "780 EUR" in out.price_note.iloc[5]
    assert "poniżej minimum" in out.price_note.iloc[6] and out.price_note.iloc[7] == "FTL: bez ceny szacunkowej"
    assert out.price_kind.iloc[9] == "szacunek" and out.price_rule.iloc[9].startswith("krótka trasa")      # także trasa bez stawki kraju (PL->SE)
    # bez dystansu w ofercie reguła czeka na odległość z położenia (analyze_orders); wyłączona reguła = stare zachowanie
    assert out.price_rule.iloc[10] != "" and "Europa" in out.price_rule.iloc[10]
    off = apply_price_rules(df, DEFAULT_RULES, True, ShortRule(enabled=False))
    assert off.price_used_eur.fillna(-1).tolist() == apply_price_rules(df, DEFAULT_RULES).price_used_eur.fillna(-1).tolist()
    custom = apply_price_rules(df, DEFAULT_RULES, True, ShortRule(max_km=200, ldm_split=3.0, price_low=111, price_high=222))
    assert custom.price_used_eur.iloc[0] == 111 and custom.price_used_eur.iloc[3] == 800 and custom.price_used_eur.iloc[2] == 780   # 250 i 300 km > 200 km: stawki krajów
    assert apply_price_rules(df, DEFAULT_RULES, False, short).price_kind.isin(["oferta", "brak"]).all()                          # szacunki wyłączone


def test_short_route_distance_from_location_when_offer_has_no_distance():
    """Oferta bez dystansu: odległość ustala się z położenia kodów (linia prosta × 1,3); oferta bez ceny wykluczona wcześniej wchodzi do wyszukiwania."""
    from ltl.costs import CostParams
    from ltl.duplicates import DupParams
    from ltl.eligibility import FleetProfile
    from ltl.pipeline import analyze_orders
    from ltl.pricing import ShortRule

    class Geo:
        pos = {("DE", "04109"): (51.34, 12.37), ("CZ", "11000"): (50.08, 14.43), ("FR", "75001"): (48.86, 2.35)}

        def __init__(self):
            self.pairs = []

        def prefetch(self, pairs, progress=None):
            self.pairs = list(pairs)
            return {"missing": 0}

        def locate(self, country, postal, city=""):
            return (*self.pos[(country, postal)], "baza")

        def save(self):
            pass
    base = dict(source="T", start_country="DE", start_postal="04109", start_city="", end_country="CZ", end_postal="11000", end_city="",
                load_date=None, unload_date=None, weight_t=5.0, ldm=2.5, distance_km=None, price_eur=None, client="K", load_type="LTL",
                vehicles="z naczepą", body="", extras="", description="", status="Do negocjacji", defaults_used="")
    far = dict(base, end_country="FR", end_postal="75001")
    df = pd.DataFrame([dict(base, id="A1"), dict(base, id="A2", ldm=1.5), dict(far, id="B1", ldm=5.0), dict(far, id="B2", ldm=1.5),
                       dict(base, id="C1", ldm=0.5), dict(base, id="D1", distance_km=500.0)])
    args = (DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=False), CostParams(), 0.0)          # bez limitu szacunku (osobny test)
    geo = Geo()
    got, use, _ = analyze_orders(df.copy(), *args, geo, short=ShortRule())
    by = got.set_index("id")
    # Lipsk -> Praga: ok. 280 km (< 300) - krótka trasa; opis wspomina szacunek z położenia
    assert by.at["A1", "price_used_eur"] == 300 and by.at["A2", "price_used_eur"] == 300 and use["A1" == got.id].all()
    assert 250 < by.at["A1", "distance_est_km"] < 300 and "z położenia kodów" in by.at["A1", "price_note"] and "ok. 2" in by.at["A1", "price_note"]
    assert by.at["A1", "price_rule"].startswith("krótka trasa do 300 km")
    # Lipsk -> Paryż ok. 1000 km: reguły krajów (Europa); 1,5 LDM x 200 = 300 < minimum 500: bez ceny
    assert by.at["B1", "price_used_eur"] == 1000 and by.at["B1", "price_rule"] == "Europa"
    assert by.at["B2", "price_kind"] == "brak" and "poniżej minimum" in by.at["B2", "exclusion"] and not use[got.id == "B2"].any()
    # 0,5 LDM jest poniżej przedziału reguły (reguły krajów: 100 EUR < minimum); D1: dystans z oferty 500 km - reguła nie dotyczy
    assert by.at["C1", "price_kind"] == "brak" and by.at["D1", "price_used_eur"] == 500 * 0 + 2.5 * 200
    assert ("DE", "04109", "") in geo.pairs and ("CZ", "11000", "") in geo.pairs
    assert "Uwaga" not in by.at["A1", "price_note"]                                                       # kody zlokalizowane dokładnie ("baza")

    class Rough(Geo):
        def locate(self, country, postal, city=""):
            return (*self.pos[(country, postal)], "prefiks" if country == "CZ" else "baza")                  # kod CZ tylko przybliżony
    rough, _, _ = analyze_orders(df.copy(), *args, Rough(), short=ShortRule())
    assert "położenie co najmniej jednego kodu jest przybliżone" in rough.set_index("id").at["A1", "price_note"]
    # wyłączona reguła: Lipsk -> Praga ma stawkę Europa (2,5 x 200 = 500), a 1,5 LDM (300 EUR) odpada pod minimum
    old, old_use, _ = analyze_orders(df.copy(), *args, Geo())
    ob = old.set_index("id")
    assert ob.at["A1", "price_used_eur"] == 500 and ob.at["A2", "price_kind"] == "brak"


def test_short_route_estimate_still_respects_cost_limit_and_is_described_when_rejected():
    from ltl.costs import CostParams
    from ltl.pricing import limit_estimates_by_cost
    df = pd.DataFrame({"price_used_eur": [300.0], "price_kind": ["szacunek"], "price_note": ["n"], "price_rule": ["krótka trasa do 300 km · 1–3,9 LDM"],
                       "exclusion": [""]})
    out = limit_estimates_by_cost(df, pd.Series([10.0]), CostParams(day_cost_eur=50.0), 2.0)           # koszt 10 km ~ 50 EUR: 300 > 2 x koszt
    assert out.price_kind.iloc[0] == "brak" and "ponad 2 x koszt zlecenia" in out.exclusion.iloc[0]


def test_price_rules_estimates_and_minimums():
    rows = [("CH", "FR", 4.0, None), ("CH", "FR", 3.0, None), ("FR", "CH", 2.0, None), ("FR", "CH", 1.9, None),
            ("FR", "GB", 2.0, None), ("FR", "GB", 1.0, None), ("GB", "FR", 4.0, None), ("GB", "FR", 3.0, None),
            ("FR", "DE", 11.9, None), ("FR", "CH", 1.0, 900.0), ("GB", "CH", 4.0, None)]
    df = pd.DataFrame(rows, columns=["start_country", "end_country", "ldm", "price_eur"])
    out = apply_price_rules(df, DEFAULT_RULES)
    # Europa (200) obejmuje FR, ale z GB i CH obowiązuje ich stawka 150 do całej Europy (także GB->CH: 150, nie 250 z „do Szwajcarii");
    # FR->DE 11,9 LDM (13,6 byłoby już FTL: bez ceny szacunkowej)
    assert out.price_used_eur.fillna(-1).tolist() == [600, -1, 500, -1, 600, -1, 600, -1, 2380, 900, 600]
    assert out.price_kind.tolist() == ["szacunek", "brak", "szacunek", "brak", "szacunek", "brak", "szacunek",
                                       "brak", "szacunek", "oferta", "szacunek"]   # GB->CH: wyższa stawka (250 > 150); FR->DE: Europa 200
    assert "poniżej minimum" in out.price_note.iloc[1] and "Europa" in out.price_note.iloc[8]
    assert (apply_price_rules(df, DEFAULT_RULES, enabled=False).price_kind != "szacunek").all()
    assert frame_to_rules(rules_to_frame(DEFAULT_RULES)) == DEFAULT_RULES


def test_stop_handling_is_two_hours_per_loading_and_unloading():
    p = CostParams()
    assert p.handling_h_per_stop == 2.0
    t = trip_time(0, 12, p)             # 6 zleceń = 12 przystanków po 2 h = 24 h pracy -> 3 dni po 9 h
    assert t["work_h"] == 24 and t["days"] == 3
    assert OptimizerParams().hard_cap_orders == 6


def test_estimated_prices_enter_variants_only_when_eligible():
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 8, 1500), ("B", 52.4, 13.5, 48.8, 2.30, 4.0, 6, None),
            ("C", 52.45, 13.45, 48.85, 2.32, 1.0, 1, None)]
    df = _orders(rows)
    for c in ("start_country", "end_country"):
        df[c] = ["DE", "DE", "DE"]
    df["end_country"] = ["FR", "GB", "GB"]
    priced = apply_price_rules(df, DEFAULT_RULES)       # B: GB, 4 LDM x 300 = 1200 (ok); C: 1 x 300 = 300 (za mało)
    priced["price_eur"] = priced["price_used_eur"]
    v, _ = find_best_combinations(priced, CostParams(), OptimizerParams(max_detour_km=500))
    assert v and set(v[0].order_ids) == {"A", "B"} and all("C" not in x.order_ids for x in v)


def test_history_dedup_filters_and_updates(tmp_path):
    st = Store(tmp_path / "h.db")
    df = parse_orders((pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text())
    assert st.record_offers(df, "2026-10-01T10:00:00") == {"new": 9, "repeated": 0}
    assert st.record_offers(df, "2026-10-02T10:00:00") == {"new": 0, "repeated": 9}      # bez duplikatów
    changed = df.copy()
    changed.loc[0, "price_eur"] = 2600.0                                                     # inna cena = nowy wpis
    assert st.record_offers(changed, "2026-10-03T10:00:00") == {"new": 1, "repeated": 8}
    h = st.query_history()
    assert len(h) == 10 and h.seen_count.max() == 3
    assert len(st.query_history(clients=["Interlogis Poland sp. z o.o."])) == 3
    assert len(st.query_history(text="walter")) == 1 and len(st.query_history(text="leeds")) == 1
    assert len(st.query_history(to_countries=["GB"], from_countries=["FR"])) == 10
    assert len(st.query_history(date_from="2026-10-03")) == 1 and len(st.query_history(date_to="2026-10-01")) == 9
    row = h[h.client.str.contains("ADAR")].iloc[[0]].copy()
    row["realized_price_eur"], row["outcome"], row["note"] = 1450.0, "zrealizowane", "telefonicznie"
    assert st.update_history(row[["id", "realized_price_eur", "outcome", "note"]]) == 1
    done = st.query_history(outcome="zrealizowane")
    assert len(done) == 1 and done.realized_price_eur.iloc[0] == 1450 and done.note.iloc[0] == "telefonicznie"
    assert st.history_clients()[0] == "Interlogis Poland sp. z o.o."
    assert st.delete_history(list(done.id)) == 1 and len(st.query_history()) == 9


def test_store_migrates_old_database_without_client(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.executescript("""CREATE TABLE saved_tables (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
            name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, n_rows INTEGER NOT NULL,
            note TEXT NOT NULL DEFAULT '', UNIQUE (kind, name));
            CREATE TABLE saved_orders (table_id INTEGER NOT NULL, row_no INTEGER NOT NULL, order_no TEXT, source TEXT,
            start_country TEXT, start_postal TEXT, start_city TEXT, end_country TEXT, end_postal TEXT, end_city TEXT,
            load_date TEXT, unload_date TEXT, weight_t REAL, ldm REAL, distance_km REAL, price_eur REAL,
            status TEXT, defaults_used TEXT, PRIMARY KEY (table_id, row_no));""")
    st = Store(path)
    st.save_orders("nowa", parse_sources([TIMOCOM_TAB]))
    assert "client" in st.load_orders("nowa").columns


def test_filter_and_merge_edits_keep_hidden_rows():
    from ltl.ordertable import filter_orders, merge_edits
    full = parse_orders((pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text())
    inter = filter_orders(full, clients=["Interlogis Poland sp. z o.o."])
    assert inter.id.tolist() == ["T7", "T8", "T9"]
    assert filter_orders(full, text="LEEDS").id.tolist() == ["T2"] and filter_orders(full, text="walter").id.tolist() == ["T6"]
    assert filter_orders(full, only_no_price=True).id.tolist() == ["T4", "T8", "T9"]
    edited = inter.copy()
    edited.loc[edited.id == "T8", "price_eur"] = 650.0                      # uzupełniona cena
    edited = edited[edited.id != "T9"]                                      # usunięty wiersz
    edited.loc[len(edited) + 100] = [None] * len(edited.columns)            # nowy wiersz bez numeru
    edited.loc[edited.id.isna(), ["start_country", "start_postal", "end_country", "end_postal", "client"]] = \
        ["FR", "75001", "GB", "SW1A 1AA", "Nowy Klient"]
    merged = merge_edits(full, inter.id.tolist(), edited)
    assert len(merged) == 9 and "T9" not in merged.id.tolist()               # 9 - 1 usunięty + 1 dodany
    assert merged.loc[merged.id == "T8", "price_eur"].iloc[0] == 650
    assert merged.loc[merged.id == "T1", "client"].iloc[0] == "Optima Logistics Group S.A."   # ukryte wiersze zostają
    new = merged[merged.id.str.startswith("M")].iloc[0]
    assert new.client == "Nowy Klient" and merged.id.is_unique


# ------------------------------------------------------------ format kart Trans.eu (prawdziwe oferty), filtry, geokodowanie
from ltl.eligibility import FleetProfile, check_eligibility

CARDS = (pathlib.Path(__file__).parent / "data" / "trans_cards.txt").read_text()


def test_cards_alignment_dates_and_fields():
    df = parse_orders(CARDS)
    assert len(df) == 43 and CARDS.count("29.10.2026\n12:") == 45          # 2 oferty to pętle (ten sam kod)
    first = df.iloc[0]
    assert (first.start_postal, first.end_postal, str(first.load_date), str(first.unload_date)) == \
        ("53021", "67100", "2026-10-30", "2026-11-02")
    assert (first.weight_t, first.ldm, first.distance_km) == (24, 13.6, 921) and first.status == "Do negocjacji"
    assert first.load_type == "FTL" and first.vehicles == "z naczepą" and first.body == "mega, standard, firanka"
    # dwa wiersze dat przy lokalizacji = okno; bierzemy początek okna
    t3 = df[df.start_postal == "38590"].iloc[0]
    assert (str(t3.load_date), str(t3.unload_date), t3.load_type, t3.ldm) == ("2026-10-29", "2026-11-02", "LTL", 1.3)
    # opis zawierający "zał IT42031" nie psuje następnych ofert; opis z dwiema lokalizacjami też
    assert df[df.start_postal == "40121"].end_postal.tolist() == ["13002", "39190"]
    muggio = df[df.start_postal == "20835"].iloc[0]
    assert (muggio.end_postal, muggio.distance_km, muggio.ldm) == ("42230", 507, 0.8) and "Muggio" in muggio.description
    # kod GB bez spacji, kod z "Miasto, Region, Kraj"
    assert {"OX2 6AA", "MK10 9AB", "NN4 7HS", "W1K 3AB", "WF5 9TG"} <= set(df.start_postal) | set(df.end_postal)
    assert df[df.start_postal == "67440"].start_city.iloc[0] == "Wielki Wschód"
    # żaden "zleceniodawca" z terminu płatności ani statusu ceny; kontakt e-mail daje domenę
    assert set(df.client) == {"", "tirolia.at"}
    assert list(df[df.start_postal == "20122"].status) != ["Za duże dla naczepy"]       # 15,4 LDM mieści się w nowym limicie zestawu (15,6 LDM / 26 t)
    small = parse_orders(CARDS, max_ldm=13.6, max_weight_t=24.0)                         # limit dawnej naczepy jest ustawieniem
    assert list(small[small.start_postal == "20122"].status) == ["Za duże dla naczepy"]


def test_foreign_prices_follow_exchange_rate_unless_edited_by_hand():
    from ltl.parsers import COLUMNS, FX_COLUMNS, parse_raw, reprice_foreign, to_dataframe
    text = ("DE 20095 Hamburg\tFR 75001 Paris\t10.12\t5,00\t3,50\t1050 km\t4 250 PLN\tFirma X\n"
            "DE 10115 Berlin\tFR 77140 Nemours\t10.12\t5,00\t3,50\t950 km\t1 200 EUR\tFirma Y\n"
            "DE 04109 Leipzig\tFR 69001 Lyon\t10.12\t5,00\t3,50\t1200 km\t900 GBP\tFirma Z\n")
    assert list(parse_orders(text).columns) == COLUMNS                      # zwykłe wczytanie (Streamlit) bez dodatkowych kolumn
    df = to_dataframe(parse_raw(text), "Timocom", keep_fx=True)
    assert list(df.columns) == COLUMNS + list(FX_COLUMNS)
    pln, eur, gbp = df.iloc[0], df.iloc[1], df.iloc[2]
    assert (pln.price_orig, pln.price_cur, pln.price_eur, pln.price_auto) == (4250, "PLN", 1000.0, 1000.0)
    assert pd.isna(eur.price_cur) and eur.price_eur == 1200 and (gbp.price_cur, round(gbp.price_eur, 2)) == ("GBP", 1044.0)
    # kurs się zmienił: PLN i GBP przeliczone, EUR bez zmian; opis i status zgodne z nową ceną
    out, changes, legacy = reprice_foreign(df, 5.0, 1.30, 1.07)
    assert legacy == 0 and {c["id"] for c in changes} == {"T1", "T3"}
    assert out.price_eur.tolist() == [850.0, 1200.0, 1170.0] and "4 250 → 850 EUR" in out.defaults_used.iloc[0] and "1 000" not in out.defaults_used.iloc[0]
    again, changes2, _ = reprice_foreign(out, 5.0, 1.30, 1.07)                # po przeliczeniu ten sam kurs nic już nie zmienia
    assert changes2 == [] and again.price_eur.tolist() == out.price_eur.tolist()
    back, changes3, _ = reprice_foreign(out, 4.25, 1.16, 1.07)                # powrót do starego kursu przywraca ceny
    assert back.price_eur.tolist() == [1000.0, 1200.0, 1044.0] and len(changes3) == 2
    # cena poprawiona ręcznie zostaje; poprawka ceny dla oferty bez ceny też
    hand = df.copy()
    hand.loc[0, "price_eur"] = 999.0
    kept, ch, _ = reprice_foreign(hand, 5.0, 1.30, 1.07)
    assert kept.price_eur.iloc[0] == 999.0 and {c["id"] for c in ch} == {"T3"}
    # cena nierealna po kursie (< 30 EUR) znika, a po zmianie kursu wraca
    tiny = df.copy()
    tiny.loc[0, ["price_orig", "price_eur", "price_auto"]] = [100.0, 23.53, 23.53]
    gone, _, _ = reprice_foreign(tiny, 4.25, 1.16, 1.07)
    assert pd.isna(gone.price_eur.iloc[0]) and gone.status.iloc[0] == "Do negocjacji" and "nierealna" in gone.defaults_used.iloc[0]
    back_again, _, _ = reprice_foreign(gone, 2.0, 1.16, 1.07)
    assert back_again.price_eur.iloc[0] == 50.0 and back_again.status.iloc[0] == "OK" and "nierealna" not in back_again.defaults_used.iloc[0]
    # starsza tabela bez zapamiętanej kwoty: nic nie przeliczamy, ale wiemy, ile ofert w walucie to dotyczy
    old, none_, legacy_n = reprice_foreign(df.drop(columns=list(FX_COLUMNS)), 5.0, 1.30, 1.07)
    assert none_ == [] and legacy_n == 2 and old.price_eur.tolist() == df.price_eur.tolist()


def test_cards_prices_currency_sanity_and_flags():
    df = parse_orders(CARDS)
    by = lambda postal: df[df.start_postal == postal].iloc[0]
    assert by("07100").price_eur == 1100 and "ADR" in by("07100").extras
    pln = by("18024")                                  # 4000 PLN przeliczone po kursie 4,25
    assert abs(pln.price_eur - 4000 / 4.25) < 0.01 and "PLN" in pln.defaults_used
    assert abs(parse_orders(CARDS, pln_per_eur=5.0)[lambda d: d.start_postal == "18024"].price_eur.iloc[0] - 800) < 0.01
    assert pd.isna(by("52000").price_eur) and "nierealna" in by("52000").defaults_used            # "1 EUR"
    assert pd.isna(by("52100").price_eur) and "za tonę" in by("52100").defaults_used              # "- PLN/t"
    assert by("76600").status in ("OK", "Do negocjacji", "Za duże dla naczepy")
    huge = df[df.weight_t == 1100].iloc[0]                                                       # literówka "1100 t"
    assert huge.status == "Za duże dla naczepy" and "waga" in huge.defaults_used and "ADR" in huge.extras
    assert "Winda" in by("69500").extras and "Winda" in df[df.weight_t == 1.1].iloc[0].extras


def test_duplicates_dropped_and_counted():
    df = parse_sources([CARDS])
    assert len(df) == 42 and df.id.is_unique
    rocca = df[df.start_postal == "84069"]
    assert len(rocca) == 1 and "×2" in rocca.iloc[0].defaults_used
    assert len(df[df.start_postal == "93600"]) == 2                    # różne ceny = osobne oferty (licytacja)


def test_fleet_eligibility_reasons():
    df = parse_sources([CARDS])
    why = check_eligibility(df, FleetProfile(exclude_cabotage=False))
    row = lambda postal: why[df[df.start_postal == postal].index[0]]
    assert row("69500") == "pojazd bez naczepy, wymaga windy"                                   # bus / solo bez naczepy
    assert why[df[df.end_postal == "39190"].index[0]] == "" and "pojazd bez naczepy" in row("40121")
    assert "nadwozie: chłodnia" in row("06018") and row("07100") == "pojazd bez naczepy, ADR"
    assert "ADR" in row("18024") and "za duże" not in row("20122")                                # 15,4 LDM mieści się w limicie 15,6 LDM
    small = parse_sources([CARDS], max_ldm=13.6, max_weight_t=24.0)                              # przy dawnym limicie naczepy: za duże
    assert "za duże" in check_eligibility(small, FleetProfile(exclude_cabotage=False))[small[small.start_postal == "20122"].index[0]]
    open_fleet = check_eligibility(df, FleetProfile(exclude_cabotage=False, semi_trailer_only=False, accepted_bodies=("firanka", "standard", "mega", "chłodnia", "jumbo"),
                                                    adr=True, tail_lift=True))
    assert (open_fleet == "").sum() > (why == "").sum()
    assert "FTL" in check_eligibility(df, FleetProfile(allow_ftl=False)).iloc[0]


def test_cabotage_excluded_and_europe_rule():
    df = pd.DataFrame([("DE", "DE", 5.0, None), ("DE", "PL", 5.0, None), ("NL", "FR", 2.0, None),
                       ("PL", "PL", 3.0, 300.0), ("FR", "ES", 5.0, None)],
                      columns=["start_country", "end_country", "ldm", "price_eur"])
    why = check_eligibility(df, FleetProfile())
    assert why.tolist() == ["kabotaż (ten sam kraj)", "", "", "kabotaż (ten sam kraj)", ""]
    assert (check_eligibility(df, FleetProfile(exclude_cabotage=False)) == "").all()
    out = apply_price_rules(df, DEFAULT_RULES)
    # DE->DE krajowe: bez szacunku; DE->PL: 5 x 200 = 1000; NL->FR: 400 < 500 -> brak; FR->ES: Europa (z FR) 1000
    assert out.price_used_eur.fillna(-1).tolist() == [-1, 1000, -1, 300, 1000]
    rules = frame_to_rules(rules_to_frame(DEFAULT_RULES))
    assert [r for r in rules if r.label == "Europa"][0].countries == ("BE", "NL", "LU", "DE", "IT", "AT", "CZ", "SK", "FR")
    for cc in ("BE", "NL", "LU", "DE", "IT", "AT", "CZ", "SK", "FR"):                        # każdy kraj Europy: 5 LDM do PL = 1000 EUR
        got = apply_price_rules(pd.DataFrame([(cc, "PL", 5.0, None), ("PL", cc, 5.0, None)],
                                             columns=["start_country", "end_country", "ldm", "price_eur"]), DEFAULT_RULES)
        assert got.price_used_eur.tolist() == [1000, 1000], cc
    assert apply_price_rules(pd.DataFrame([("ES", "PL", 5.0, None)], columns=["start_country", "end_country", "ldm", "price_eur"]),
                             DEFAULT_RULES).price_kind.tolist() == ["brak"]                   # Hiszpania nie jest w regule


def test_saved_benelux_rule_is_migrated_to_europe_keeping_user_prices():
    from ltl.settings import RULES_KEY, sanitize
    old = [{"Aktywna": True, "Reguła": "z/do BENELUX i DE", "Kierunek": "z lub do kraju", "Kraj": "BE,NL,LU,DE", "EUR/LDM": 230.0,
            "Min. przychód (EUR)": 600.0},
           {"Aktywna": True, "Reguła": "z/do BENELUX i DE", "Kierunek": "z lub do kraju", "Kraj": "NL,DE", "EUR/LDM": 200.0,
            "Min. przychód (EUR)": 500.0},                                                       # własna zmiana krajów - zostaje
           {"Aktywna": False, "Reguła": "do Anglii", "Kierunek": "do kraju (rozładunek)", "Kraj": "GB", "EUR/LDM": 300.0,
            "Min. przychód (EUR)": 500.0}]
    out = sanitize({RULES_KEY: old})[RULES_KEY]
    assert out[0]["Reguła"] == "Europa" and out[0]["Kraj"] == "BE,NL,LU,DE,IT,AT,CZ,SK,FR"
    assert out[0]["Wyjątki (zał.>rozł.)"] == "GB>*,CH>*"
    v1 = [{**out[0], "Wyjątki (zał.>rozł.)": "GB>FR,CH>FR"}, {**out[0], "Reguła": "Europa", "Wyjątki (zał.>rozł.)": "GB>FR"}]
    mig = sanitize({RULES_KEY: v1})[RULES_KEY]
    assert mig[0]["Wyjątki (zał.>rozł.)"] == out[0]["Wyjątki (zał.>rozł.)"] and mig[1]["Wyjątki (zał.>rozł.)"] == "GB>FR"   # własne zostają
    assert out[0]["EUR/LDM"] == 230.0 and out[0]["Min. przychód (EUR)"] == 600.0               # stawka użytkownika bez zmian
    assert out[1] == old[1]
    assert out[2] == {**old[2], "Wyjątki (zał.>rozł.)": "CH>*"}                      # „do Anglii" nie dotyczy tras z CH (tam stawka z CH)


def test_code_search():
    from ltl.ordertable import code_match, filter_orders, parse_codes
    df = parse_sources([CARDS])
    it = filter_orders(df, from_codes="IT 20")
    assert 0 < len(it) < len(df)
    assert all(p.startswith("20") and c == "IT" for c, p in zip(it.start_country, it.start_postal))
    assert len(filter_orders(df, from_codes="20")) >= len(it)                # bez kraju też działa
    both = filter_orders(df, from_codes="IT", to_codes="FR")
    assert len(both) and set(both.start_country) == {"IT"} and set(both.end_country) == {"FR"}
    assert parse_codes("DE 20, fr-77;\n 00-0") == ["DE20", "FR77", "000"] and code_match("PL", "00-001", ["00"])
    assert len(filter_orders(df, from_codes=" , ")) == len(df)               # puste kody = brak filtra


def test_same_cargo_offered_twice_never_combined():
    rows = [("A1", 52.5, 13.4, 48.9, 2.35, 2.0, 2.0, 900), ("A2", 52.5, 13.4, 48.9, 2.35, 2.0, 2.0, 950),
            ("B", 52.4, 13.5, 48.8, 2.30, 2.0, 2.0, 800)]
    df = _orders(rows)
    df["load_date"] = [pd.Timestamp("2026-10-30").date()] * 3
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=500))
    assert v and all(not ({"A1", "A2"} <= set(x.order_ids)) for x in v)
    assert any({"A1", "B"} <= set(x.order_ids) or {"A2", "B"} <= set(x.order_ids) for x in v)


def test_domestic_routes_do_not_get_cross_border_estimates():
    df = pd.DataFrame([("GB", "GB", 11.9, None), ("GB", "FR", 11.9, None)],
                      columns=["start_country", "end_country", "ldm", "price_eur"])
    out = apply_price_rules(df, DEFAULT_RULES)
    assert out.price_kind.tolist() == ["brak", "szacunek"] and out.price_used_eur.iloc[1] == 11.9 * 150      # GB->FR: wyjątek Europy, stawka z GB


def test_geocoder_prefetch_parallel_and_budget(monkeypatch):
    from ltl.geo import Geocoder
    g = Geocoder(online=True, cache_path=None)
    calls = []
    monkeypatch.setattr(g, "_fetch", lambda c, code: (calls.append(code) or (50.0, 5.0)) if code not in ("99999", "NOM") else None)
    monkeypatch.setattr(g, "_fetch_nominatim", lambda c, p: (51.0, 6.0) if p == "NOM" else None)
    pairs = [("FR", "75001"), ("FR", "75001"), ("GB", "OX2 6AA"), ("GB", "OX2 1AA"), ("FR", "99999"), ("DE", "NOM")]
    ticks = []
    st = g.prefetch(pairs, progress=lambda d, t: ticks.append((d, t)), max_nominatim=5)
    assert sorted(calls) == ["75001", "OX2"] and st["total"] == 4 and ticks[-1] == (4, 4)    # GB: jeden człon = jedno zapytanie
    assert g.locate("GB", "OX2 6AA")[2] == "cache" and g.locate("FR", "99999")[2] == "kraj"


# ------------------------------------------------------------ mapa: uproszczenie linii, odcinki zerowe, bezpieczeństwo etykiet
def test_simplify_shape_keeps_endpoints_and_shape():
    import numpy as np
    from ltl.mapview import simplify_shape
    t = np.linspace(0, 20, 20000)
    shape = np.column_stack([48 + 0.3 * np.sin(t / 3) + 0.0005 * np.cos(50 * t), 2 + t * 0.05])
    out = np.asarray(simplify_shape(shape, tol_m=25))
    assert len(out) < len(shape) / 5 and tuple(out[0]) == tuple(shape[0]) and tuple(out[-1]) == tuple(shape[-1])
    # każdy oryginalny punkt leży blisko uproszczonej linii (tolerancja ~ 25 m + zapas)
    from ltl.geo import haversine_km
    idx = np.searchsorted(out[:, 1], shape[::97, 1]).clip(1, len(out) - 1)
    a, b = out[idx - 1], out[idx]
    frac = np.clip((shape[::97, 1] - a[:, 1]) / (b[:, 1] - a[:, 1]), 0, 1)
    interp = a + (b - a) * frac[:, None]
    assert haversine_km(shape[::97, 0], shape[::97, 1], interp[:, 0], interp[:, 1]).max() < 0.12   # błąd pionowy bywa większy od prostopadłego (25 m)
    short = [(50.0, 10.0), (50.1, 10.1)]
    assert simplify_shape(short) == [[50.0, 10.0], [50.1, 10.1]]


def test_consecutive_stops_in_same_place_need_no_routing_request():
    srv, url = fake_valhalla.start()
    fake_valhalla.REQUESTS.clear()
    pts = [{"lat": 48.86, "lon": 2.35}, {"lat": 48.86, "lon": 2.35}, {"lat": 48.9, "lon": 2.4}]
    r = route_valhalla(pts, TruckProfile(), url)
    assert r.is_real and len(r.legs) == 2 and r.legs[0].km == 0 and len(fake_valhalla.REQUESTS) == 1
    srv.shutdown()


def test_fake_server_ferry_is_detected_as_channel_crossing():
    srv, url = fake_valhalla.start()
    r = route_valhalla([{"lat": 48.86, "lon": 2.35}, {"lat": 51.5, "lon": -0.12}], TruckProfile(), url)
    kinds = [(c.kind, c.name) for c in detect_crossings(r)]
    assert kinds == [("channel_ferry", "prom Calais–Dover")]
    back = route_valhalla([{"lat": 53.4, "lon": -1.5}, {"lat": 49.0, "lon": 2.5}], TruckProfile(), url)
    assert [c.kind for c in detect_crossings(back)] == ["channel_ferry"]
    srv.shutdown()


def test_parse_orders_old_formats_unchanged_by_card_mode():
    # kolumna nie-kartowa: dwa lokalizacje w opisie nie mogą rozbić wiersza tabeli
    row = "FR 77140 Nemours\tGB G1 1 Glasgow\t07.10\t22,00\t13,60\t1176 km\t2 500 EUR\tFirma X (zał. IT42031)\n"
    r = parse_orders(row).iloc[0]
    assert (r.start_postal, r.end_postal, r.price_eur) == ("77140", "G1 1", 2500)


def test_other_ferries_named_by_ports():
    from ltl.regions import port_ferry_name
    assert port_ferry_name((38.22, 15.64), (38.19, 15.55)) == "prom Villa San Giovanni–Messyna"
    assert port_ferry_name((40.92, 9.50), (43.55, 10.30)) == "prom Olbia–Livorno"
    assert port_ferry_name((10.0, 10.0), (11.0, 11.0)) is None
    sicily = _leg([(38.4, 15.8), (38.22, 15.64), (38.19, 15.55), (38.0, 15.4)], [
        {"type": 28, "names": [], "instruction": "", "begin": (38.22, 15.64), "end": (38.22, 15.64)},
        {"type": 29, "names": [], "instruction": "", "begin": (38.19, 15.55), "end": (38.19, 15.55)}])
    c = detect_crossings(RouteResult(legs=[sicily], is_real=True))
    assert [(x.kind, x.name) for x in c] == [("ferry", "prom Villa San Giovanni–Messyna")]


def test_ldm_from_dimensions_in_description():
    from ltl.parsers import ldm_from_dimensions
    cases = {"1 x 420x220x220 / 1000kg": 3.85, "2 x 120x80x220 / 348kg": 0.8, "3 x 100x120x200, 2250kg": 1.5,
             "4 pal : 120*80*143 // 633 KGS TOTAL": 1.6, "7 pal 80*120 + 4 pal 100*120": 4.8,
             "2 pal 1.28 X 0.75 X 1.30) Załadunek: bokiem": 0.8, "1pal 120x80x40 / no change": 0.4,
             "5 x 120x80x190 / 600kg 1:1": 2.0}
    for text, want in cases.items():
        assert abs(ldm_from_dimensions(text) - want) < 0.02, (text, ldm_from_dimensions(text))
    assert ldm_from_dimensions("Załadunek: bokiem, górą") is None and ldm_from_dimensions("FTL CONFIRMED") is None


def test_missing_ldm_estimated_from_description_dimensions_not_only_from_weight():
    df = parse_orders(CARDS)
    row = df[(df.start_postal == "69160")].iloc[0]       # 1 t, "1 x 420x220x220": LDM z wymiarów (3,85), nie z wagi (0,57)
    assert abs(row.ldm - 3.85) < 0.02 and "wymiar" in row.defaults_used
    m = df[df.start_postal == "MK10 9AB"].iloc[0] if (df.start_postal == "MK10 9AB").any() else df[df.end_postal == "93290"].iloc[0]
    assert abs(m.ldm - 1.6) < 0.02                       # "4 pal : 120*80*143"


def test_variant_detail_tables_and_price_per_km():
    from ltl.ranking import Ranked
    from ltl.route_edit import route_for_variant
    from ltl.routing import TruckProfile
    from ltl.variant_detail import order_table, route_chain_html, stop_table
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 8, 1500), ("B", 52.4, 13.5, 48.8, 2.30, 4.0, 6, 900)]
    df = _orders(rows)
    df["start_country"], df["end_country"] = ["DE", "DE"], ["FR", "FR"]
    for c, v in (("start_postal", "10115"), ("end_postal", "75001"), ("start_city", "Berlin"), ("end_city", "Paryż")):
        df[c] = v
    df["client"] = ["", "ACME"]
    df["load_date"] = df["unload_date"] = pd.Timestamp("2026-10-30").date()
    df["distance_km"] = float("nan")
    df["distance_est_km"] = [1050.0, 1050.0]
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=500))
    route = route_for_variant(v[0], [], TruckProfile(), "none", "", "", 65.0)
    st_df = stop_table(v[0], route, df)
    assert len(st_df) == 4 and st_df["Operacja"].str.contains("🟢▲").sum() == 2 and st_df["Operacja"].str.contains("🔴▼").sum() == 2
    assert st_df["Na naczepie po"].iloc[-1] == "0.0 LDM · 0.0 t"              # po ostatnim rozładunku naczepa pusta
    assert st_df["Do następnego"].iloc[-1] == "—" and st_df["Od startu (km)"].is_monotonic_increasing
    od = order_table(v[0], df, {"A"})
    assert set(od["Zlecenie"]) == {"A", "B"} and od.set_index("Zlecenie").loc["A", "Cena z"] == "szacunek"
    assert od["Kody do wyszukania"].iloc[0] == "DE 10115 → FR 75001" and od["EUR/km"].notna().all()
    a = od.set_index("Zlecenie").loc["A"]                                      # każde zlecenie osobno: własny dystans, EUR/LDM i t/LDM
    assert a["Km"] == 1050 and a["EUR/LDM"] == 250.0 and a["t/LDM"] == round(8 / 6, 2) and a["EUR/km"] == round(1500 / 1050, 2)
    zero = df.copy(); zero.loc[0, "ldm"] = 0.0; zero["distance_est_km"] = [float("nan"), 1050.0]
    z = order_table(v[0], zero, set()).set_index("Zlecenie").loc["A"]
    assert z["EUR/LDM"] is None or pd.isna(z["EUR/LDM"]) and pd.isna(z["t/LDM"]) and pd.isna(z["Km"])     # brak LDM / dystansu: puste, bez błędu
    html = route_chain_html(v[0])
    assert html.count("#1a9850") == 2 and html.count("#d73027") == 2          # zielone ▲ załadunki, czerwone ▼ rozładunki
    fr = ranked_to_frame([Ranked(v[0], route, evaluate_route(v[0], route, CostParams()))])
    assert fr["Cena/km (EUR)"].iloc[0] == round(fr["Przychód (EUR)"].iloc[0] / fr["Dystans (km)"].iloc[0], 2) or \
        abs(fr["Cena/km (EUR)"].iloc[0] - fr["Przychód (EUR)"].iloc[0] / fr["Dystans (km)"].iloc[0]) < 0.01
    assert fr["Trasa"].iloc[0].count("🟢▲") == 2 and fr["Trasa"].iloc[0].count("🔴▼") == 2


def test_vehicle_origin_adds_empty_leg_and_changes_ranking():
    from ltl.optimizer import Stop
    from ltl.route_edit import route_for_variant
    from ltl.routing import TruckProfile
    from ltl.variant_detail import stop_table
    # A: Berlin -> Paryż, B: Poznań -> Lyon (po drodze), C: Madryt -> Lizbona (daleko od reszty)
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500),
            ("C", 40.4, -3.7, 38.7, -9.1, 6.0, 10, 1500), ("D", 40.5, -3.6, 38.8, -9.0, 6.0, 10, 1500)]
    df = _orders(rows)
    base, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800))
    far = Stop("START", "S", "PL", "00-001", "", 52.2, 21.0)             # Warszawa: blisko A/B, daleko od C/D
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), far)
    assert all(x.stops[0].kind == "S" and x.stops[0].order_id == "START" for x in v)
    top = [x for x in v if set(x.order_ids) == {"A", "B"}][0]
    nob = [x for x in base if set(x.order_ids) == {"A", "B"}][0]
    assert top.empty_km > nob.empty_km and top.total_km > nob.total_km and top.profit < nob.profit
    assert len(top.stops) == len(nob.stops) + 1
    cd = [x for x in v if set(x.order_ids) == {"C", "D"}][0]
    assert cd.empty_km > 1000                                         # dojazd z Warszawy do Madrytu
    # koszt obsługi liczony tylko dla załadunków i rozładunków (start nie dolicza 2 h)
    r = route_for_variant(top, [], TruckProfile(), "none", "", "", 65.0)
    ev = evaluate_route(top, r, CostParams())
    assert ev["empty_km"] > 0 and ev["work_h"] == ev["drive_h"] + 4 * CostParams().handling_h_per_stop
    tbl = stop_table(top, r, df.assign(client="", unload_date=None))
    assert tbl["Operacja"].iloc[0].startswith("🏁") and len(tbl) == len(top.stops)


def test_variant_key_depends_on_origin_location():
    from ltl.optimizer import Stop
    from ltl.ranking import variant_key
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    k = [variant_key(find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), o)[0][0])
         for o in (Stop("START", "S", "PL", "1", "", 52.0, 17.0), Stop("START", "S", "PL", "2", "", 51.0, 19.0), None)]
    assert len(set(k)) == 3


def test_mandatory_waypoint_inserted_at_cheapest_place_and_costed():
    from ltl.optimizer import Stop
    from ltl.ranking import variant_key
    from ltl.route_edit import route_for_variant
    from ltl.routing import TruckProfile
    # A: Berlin -> Paryż, B: Poznań -> Lyon; punkt dodatkowy: Kolonia (po drodze Berlin -> Paryż)
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    p = OptimizerParams(max_detour_km=800)
    base, _ = find_best_combinations(df, CostParams(), p)
    on_way = Stop("P1", "W", "DE", "50667", "Kolonia", 50.94, 6.96)
    v, _ = find_best_combinations(df, CostParams(), p, None, (on_way,))
    top = [x for x in v if set(x.order_ids) == {"A", "B"}][0]
    kinds = [s.kind for s in top.stops]
    assert kinds.count("W") == 1 and kinds[0] != "W" and kinds[-1] != "W"      # po drodze, nie na końcach
    nob = [x for x in base if set(x.order_ids) == {"A", "B"}][0]
    assert top.total_km >= nob.total_km and top.total_km - nob.total_km < 150   # Kolonia leży prawie po drodze
    far = Stop("P1", "W", "ES", "28001", "Madryt", 40.4, -3.7)
    v2, _ = find_best_combinations(df, CostParams(), p, None, (far,))
    top2 = [x for x in v2 if set(x.order_ids) == {"A", "B"}][0]
    assert top2.total_km - nob.total_km > 1500 and top2.profit < top.profit      # daleki punkt mocno obniża zysk
    assert variant_key(top) != variant_key(top2)
    # postój w punkcie wlicza się do czasu pracy i nie jest liczony jak załadunek
    r = route_for_variant(top, [], TruckProfile(), "none", "", "", 65.0)
    c0, c1 = CostParams(), CostParams(waypoint_stop_h=3.0)
    e0, e1 = evaluate_route(top, r, c0), evaluate_route(top, r, c1)
    assert abs((e1["work_h"] - e0["work_h"]) - 3.0) < 1e-9 and e0["work_h"] == e0["drive_h"] + 4 * c0.handling_h_per_stop
    # start + punkt dodatkowy razem
    start = Stop("START", "S", "PL", "00-001", "", 52.2, 21.0)
    v3, _ = find_best_combinations(df, CostParams(), p, start, (on_way,))
    k3 = [s.kind for s in [x for x in v3 if set(x.order_ids) == {"A", "B"}][0].stops]
    assert k3[0] == "S" and k3.count("W") == 1 and k3[-1] != "W"


def test_password_check_and_db_backup(tmp_path):
    import sqlite3, sys
    from ltl.auth import password_ok
    assert password_ok("tajne", "tajne") and not password_ok("inne", "tajne") and not password_ok("", "")
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
    from backup_db import backup
    st = Store(tmp_path / "x.db")
    df = parse_orders((pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text())
    st.record_offers(df, "2026-10-01T10:00:00")
    for _ in range(3):
        out = backup(tmp_path / "x.db", tmp_path / "bk", keep=2)
    assert len(list((tmp_path / "bk").glob("*.db"))) <= 3 and Store(out).history_count() == 9
    mode = sqlite3.connect(tmp_path / "x.db").execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"


def test_waypoint_with_own_cargo_is_forced_into_every_variant():
    from ltl.optimizer import Stop
    from ltl.ownpoints import build_extra_points
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500),
            ("C", 40.4, -3.7, 38.7, -9.1, 6.0, 10, 1500), ("D", 52.5, 13.5, 48.8, 2.4, 11.0, 18, 1800)]
    df = _orders(rows)
    stops, own, notes = build_extra_points(
        [{"country": "DE", "postal": "50667", "desc": "Kolonia", "ldm": 3, "price": 400,
          "drop_country": "FR", "drop_postal": "75001"}],
        lambda c, p: (50.94, 6.96, "cache") if c == "DE" else (48.86, 2.34, "cache"))
    assert not stops and not notes and list(own["id"]) == ["P1"] and own.loc[0, "ldm"] == 3
    own = own.reindex(columns=df.columns.union(own.columns))
    full = pd.concat([df, own], ignore_index=True)
    v, _ = find_best_combinations(full, CostParams(), OptimizerParams(max_detour_km=800, max_ldm=13.6, max_weight_t=24.0), None, (), ("P1",))
    assert v and all("P1" in x.order_ids for x in v)                       # własny ładunek jest w każdym wariancie
    assert all(x.peak_ldm <= 13.6 + 1e-9 for x in v)
    assert not any({"D", "P1"} <= set(x.order_ids) and x.peak_ldm > 13.6 for x in v)   # D (11 LDM) + 3 LDM mieści się tylko po rozładunku
    assert all(x.revenue >= 400 for x in v)
    # odbiór własnego ładunku jest w punkcie dodatkowym, a zrzut po nim
    t = [x for x in v if set(x.order_ids) >= {"A", "P1"}][0]
    keys = [(s.order_id, s.kind) for s in t.stops]
    assert keys.index(("P1", "L")) < keys.index(("P1", "U"))
    # bez ceny = 0 EUR, ładunek za duży / bez zrzutu = zwykły przystanek z uwagą
    s2, own2, n2 = build_extra_points(
        [{"country": "PL", "postal": "00-001", "ldm": 5}, {"country": "PL", "postal": "00-002", "ldm": 20,
                                                           "drop_postal": "10-001"}, {"postal": "00-003"}],
        lambda c, p: (52.0, 21.0, "cache"))
    assert len(s2) == 3 and own2.empty and len(n2) == 2
    # tylko własny ładunek + jedno zlecenie z giełdy też daje wariant
    v1, _ = find_best_combinations(pd.concat([df.iloc[[0]], own], ignore_index=True), CostParams(),
                                   OptimizerParams(max_detour_km=800), None, (), ("P1",))
    assert v1 and set(v1[0].order_ids) == {"A", "P1"}


def test_file_formats_tabular_utf16_and_source_report():
    import datetime, io
    from ltl.ingest import UnreadableFile, parse_sources_report, read_uploaded
    vert = (pathlib.Path(__file__).parent / "data" / "timocom_vertical.txt").read_text()
    # UTF-16 (Excel „Tekst Unicode”, Notatnik) - kiedyś dawało 0 ofert
    assert len(parse_sources([read_uploaded("a.txt", vert.encode("utf-16"))])) == 9
    assert len(parse_sources([read_uploaded("a.txt", vert.encode("utf-16-le"))])) == 9
    # arkusz: kraj, kod i miasto w osobnych kolumnach, data Excela, waga/LDM/cena, klient - rozpoznane po nagłówkach
    df = pd.DataFrame([["DE", "20095", "Hamburg", "Polska", "00-001", "Warszawa", datetime.date(2026, 10, 30), 5.2, 3.5, 900.0, "ACME"],
                       ["FR", "67100", "Strasburg", "IT", "20122", "Mediolan", datetime.date(2026, 10, 31), 8.0, 6.0, None, "Beta"]],
                      columns=["Kraj zał", "Kod zał", "Miasto zał", "Kraj rozł", "Kod rozł", "Miasto rozł", "Data załadunku",
                               "Waga (t)", "LDM", "Cena (EUR)", "Zleceniodawca"])
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    out = parse_sources([read_uploaded("o.xlsx", buf.getvalue())])
    assert len(out) == 2 and out.start_country.tolist() == ["DE", "FR"] and out.end_country.tolist() == ["PL", "IT"]
    assert out.end_postal.tolist() == ["00-001", "20122"] and out.ldm.tolist() == [3.5, 6.0]
    assert out.price_eur.tolist()[0] == 900.0 and pd.isna(out.price_eur.iloc[1]) and out.client.tolist() == ["ACME", "Beta"]
    assert str(out.load_date.iloc[0]) == "2026-10-30"
    # csv ze średnikami w cp1250, ceny w PLN z nagłówka
    csv_bytes = "Załadunek;Rozładunek;Waga (kg);LDM;Cena PLN\nDE 20095 Hamburg;PL 00-001 Warszawa;5200;3,5;4250\n".encode("cp1250")
    one = parse_sources([read_uploaded("o.csv", csv_bytes)])
    assert len(one) == 1 and one.weight_t.iloc[0] == 5.2 and abs(one.price_eur.iloc[0] - 1000.0) < 1
    # raport źródeł: powtórzenia z innego źródła pomijane, puste źródło nie psuje wyniku
    both, rep = parse_sources_report([("Wklejony tekst", vert), ("plik.txt", vert), ("pusty.txt", "")])
    assert len(both) == 9 and rep[0]["kept"] == 9 and rep[1]["found"] == 9 and rep[1]["kept"] == 0 and rep[2]["empty"]
    _, rep2 = parse_sources_report([("śmieci.txt", "to nie są oferty\nnic tu nie ma")])
    assert rep2[0]["found"] == 0 and not rep2[0]["empty"]
    try:
        read_uploaded("zly.xlsx", b"to nie jest arkusz")
        raise AssertionError("powinien być błąd")
    except UnreadableFile as e:
        assert "arkusz" in str(e)
    # wklejka z giełdy zapisana jako .txt z tabulacjami (bez nagłówków) zostaje bez zmian
    tab_txt = "DE 20095 Hamburg\tPL 00-001 Warszawa\t30.10.2026\t5,2 t\t900 EUR"
    assert read_uploaded("w.txt", tab_txt.encode()) == tab_txt


def test_own_cargo_pickup_date_limits_matching_orders():
    import datetime
    from ltl.ownpoints import build_extra_points
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    df["load_date"] = [datetime.date(2026, 11, 2), datetime.date(2026, 11, 20)]
    _, own, _ = build_extra_points([{"country": "DE", "postal": "50667", "ldm": 2, "date": "2026-11-03",
                                     "drop_country": "FR", "drop_postal": "75001"}], lambda c, p: (50.9, 7.0, "cache"))
    assert own.loc[0, "load_date"] == datetime.date(2026, 11, 3)
    full = pd.concat([df, own.reindex(columns=df.columns.union(own.columns))], ignore_index=True)
    v, _ = find_best_combinations(full, CostParams(), OptimizerParams(max_detour_km=2000), None, (), ("P1",))
    # B ma załadunek 17 dni po odbiorze własnego ładunku (limit 3 dni): nigdy razem z P1
    assert v and all("B" not in x.order_ids for x in v) and any("A" in x.order_ids for x in v)
    _, own2, _ = build_extra_points([{"postal": "50667", "country": "DE", "ldm": 2, "drop_postal": "75001", "drop_country": "FR"}],
                                    lambda c, p: (50.9, 7.0, "cache"))
    assert own2.loc[0, "load_date"] is None          # bez daty: bez ograniczenia


def test_own_cargo_date_two_digit_year_and_invalid_values():
    import datetime
    from ltl.ownpoints import _date
    assert _date(datetime.date(26, 11, 2)) == datetime.date(2026, 11, 2)
    assert _date(pd.Timestamp("2026-11-02")) == datetime.date(2026, 11, 2)
    assert _date("2026-11-02") == datetime.date(2026, 11, 2)
    assert _date(None) is None and _date(float("nan")) is None and _date(pd.NaT) is None and _date("to nie data") is None


def test_near_duplicates_same_codes_similar_codes_and_date_ignoring_weight_ldm():
    import datetime, time
    from ltl.duplicates import DupParams, find_duplicates, is_duplicate, prefix, similar_place

    def r(i, sc, sp, ec, ep, w, l, d=datetime.date(2026, 11, 2), city_a="", city_b=""):
        return dict(id=i, start_country=sc, start_postal=sp, start_city=city_a, end_country=ec, end_postal=ep,
                    end_city=city_b, weight_t=w, ldm=l, load_date=d)

    df = pd.DataFrame([r("A", "DE", "20095", "PL", "00-001", 5, 3, city_a="Hamburg", city_b="Warszawa"),
                       r("B", "DE", "20095", "PL", "00-001", 5.2, 3.1, city_a="Altona", city_b="Mokotów"),   # inne miejscowości
                       r("C", "DE", "20099", "PL", "00-001", 5, 3),            # odbiór: podobny kod, zrzut identyczny
                       r("D", "DE", "20095", "PL", "00-002", 5, 3),            # odbiór identyczny, zrzut podobny
                       r("E", "DE", "30095", "PL", "00-001", 5, 3),            # inny rejon odbioru
                       r("F", "DE", "20095", "PL", "00-001", 9, 3),            # inna waga - te same punkty = duplikat
                       r("G", "DE", "20095", "PL", "00-001", 5, 6),            # inny LDM - te same punkty = duplikat
                       r("H", "DE", "20095", "PL", "00-001", 5, 3, d=datetime.date(2026, 11, 5)),   # inna data
                       r("I", "DE", "21095", "PL", "01-001", 5, 3),            # oba końce tylko "podobne" (inne rejony)
                       r("J", "DE", "20095", "FR", "00-001", 5, 3)])           # inny kraj zrzutu
    prio = pd.Series([100, 300, 10, 50, 10, 10, 10, 10, 10, 10], index=df.index)
    dup = find_duplicates(df, prio)
    assert dup == {0: "B", 2: "B", 3: "B", 5: "B", 6: "B"}     # zostaje B (najwyższy priorytet); waga i LDM nie mają znaczenia
    assert find_duplicates(df, prio, DupParams(enabled=False)) == {}
    assert find_duplicates(df, prio, DupParams(prefix_len=5)).keys() == {0, 5, 6}                                    # ostry próg: te same kody
    nan = df.copy()
    nan.loc[nan.id == "B", ["weight_t", "ldm"]] = float("nan")                                                       # brak wagi/LDM też nie przeszkadza
    assert find_duplicates(nan, prio).keys() == dup.keys()
    # wyższy priorytet (kwalifikuje się do zestawu) wygrywa nawet z droższą ofertą
    assert find_duplicates(df.head(2), pd.Series([1e9, 900.0], index=df.index[:2])) == {1: "A"}
    # GB: porównanie po części przed spacją, kody krótsze niż próg muszą być identyczne
    assert prefix("GB", "WF5 9TG", 3) == "WF5" and similar_place("GB", "WF5 9TG", "GB", "WF5 1AB", 3)
    assert not similar_place("GB", "WF5 9TG", "GB", "WF6 9TG", 3) and not similar_place("PL", "00-001", "DE", "00001", 3)
    assert similar_place("BE", "1000", "BE", "1000", 5) and not similar_place("BE", "1000", "BE", "1001", 5)
    # szybkość: 700 ofert
    big = pd.concat([df.assign(id=df.id + str(k)) for k in range(70)], ignore_index=True)
    t = time.time()
    find_duplicates(big, pd.Series(0.0, index=big.index))
    assert time.time() - t < 5


def _win(day, h1, h2):
    from ltl.schedule import to_h
    import datetime as _dt
    return (to_h(_dt.datetime(2026, 11, day, h1)), to_h(_dt.datetime(2026, 11, day, h2)))


def test_schedule_simulation_rest_waiting_windows_and_tolerance():
    from ltl.schedule import ScheduleParams, StopSpec, from_h, simulate
    p = ScheduleParams()
    L = StopSpec("L", "A", _win(2, 8, 12), 2)
    U = StopSpec("U", "A", _win(3, 6, 18), 2)
    r = simulate([13.0], [L, U], p)                                   # 2 h obsługi + 13 h jazdy: odpoczynek dobowy w drodze
    assert r.feasible and from_h(r.stops[0].arrive_h).hour == 8 and r.stops[1].rest_h == 11.0
    assert from_h(r.stops[1].arrive_h).strftime("%d %H:%M") == "03 10:00" and abs(r.total_h - 28) < 1e-6
    # przyjazd przed otwarciem okna = czekanie; za późno = niezgodne z terminami, tolerancja to łagodzi
    early = simulate([1.0], [StopSpec("S", "S"), StopSpec("L", "A", _win(2, 8, 12), 2)], ScheduleParams(start_at=from_h(_win(2, 6, 7)[0])))
    assert early.feasible and early.stops[1].wait_h == 1.0            # start 6:00 + 1 h jazdy = 7:00, okno od 8:00
    assert simulate([5.0], [StopSpec("S", "S"), StopSpec("L", "A", _win(2, 8, 12), 2)],
                    ScheduleParams(start_at=from_h(_win(2, 8, 9)[0]))).feasible is False   # 8:00 + 5 h = 13:00 > 12:00
    assert simulate([5.0], [StopSpec("S", "S"), StopSpec("L", "A", _win(2, 8, 12), 2)],
                    ScheduleParams(start_at=from_h(_win(2, 8, 9)[0]), tolerance_h=1.5)).feasible
    # limity jazdy: 56 h w tygodniu -> odpoczynek tygodniowy
    long = simulate([20.0] * 4, [StopSpec("S", "S")] + [StopSpec("W", f"P{i}") for i in range(4)], ScheduleParams(start_at=from_h(_win(2, 6, 7)[0])))
    assert long.rest_h >= 48 and long.stops[-1].rest_h > 0 or long.rest_h >= 48
    # start automatyczny: pojazd rusza tak, by zdążyć na początek pierwszego okna (bez czekania)
    auto = simulate([6.0], [StopSpec("S", "S"), StopSpec("L", "A", _win(5, 8, 12), 2)], p)
    assert from_h(auto.stops[1].arrive_h).strftime("%d %H:%M") == "05 08:00" and auto.stops[1].wait_h == 0
    assert from_h(auto.start_h).strftime("%d %H:%M") == "05 02:00"


def test_order_windows_from_columns_and_date_only_defaults():
    import datetime as _dt
    from ltl.schedule import ScheduleParams, from_h, order_windows, resolve_window, sync_windows
    p = ScheduleParams()
    df = pd.DataFrame([{"id": "A", "load_date": _dt.date(2026, 11, 2), "unload_date": _dt.date(2026, 11, 3),
                        "load_from": pd.Timestamp("2026-11-02 08:00"), "load_to": pd.Timestamp("2026-11-02 15:00"),
                        "unload_from": pd.NaT, "unload_to": pd.NaT},
                       {"id": "B", "load_date": _dt.date(2026, 11, 2), "unload_date": None,
                        "load_from": pd.Timestamp("2026-11-02 00:00:00"), "load_to": pd.Timestamp("2026-11-04 23:59:59"),
                        "unload_from": pd.NaT, "unload_to": pd.NaT}])
    w = order_windows(df, p)
    assert (from_h(w["A"]["L"][0]).hour, from_h(w["A"]["L"][1]).hour) == (8, 15)       # godziny z oferty
    assert (from_h(w["A"]["U"][0]).hour, from_h(w["A"]["U"][1]).hour) == (6, 18)       # sama data = godziny przeładunków
    assert from_h(w["B"]["L"][1]).strftime("%d %H") == "04 18" and w["B"]["U"] is None   # zakres dat, brak rozładunku = bez okna
    assert resolve_window(None, None, None, p) is None
    # ręczna zmiana daty unieważnia stare godziny z oferty
    changed = df.copy()
    changed.loc[0, "load_date"] = _dt.date(2026, 11, 9)
    assert pd.isna(sync_windows(changed).loc[0, "load_from"])


def test_cards_give_time_windows_and_storage_roundtrip(tmp_path):
    df = parse_sources([CARDS])
    first = df[df.start_postal == "53021"].iloc[0]                       # "30.10, 13:00" ... "02.11, 08:00"
    assert str(first.load_from) == "2026-10-30 13:00:00" and str(first.unload_from) == "2026-11-02 08:00:00"
    two = df[df.start_postal == "57800"].iloc[0]                         # "30.10, 08:00 - 15:00"
    assert (str(two.load_from), str(two.load_to)) == ("2026-10-30 08:00:00", "2026-10-30 15:00:00")
    ranged = df[df.start_postal == "38590"].iloc[0]                      # dwie linie dat: 29.10 12:00 -> 02.11 12:00
    assert (str(ranged.load_from), str(ranged.load_to)) == ("2026-10-29 12:00:00", "2026-11-02 12:00:00")
    st = Store(tmp_path / "w.db")
    st.save_orders("okna", df)
    back = st.load_orders("okna")
    assert back.load_from.notna().sum() == df.load_from.notna().sum() and back.load_to.iloc[0] == df.load_to.iloc[0]


def test_optimizer_orders_stops_by_windows_and_rejects_impossible():
    import datetime as _dt
    from ltl.optimizer import TimeCtx
    from ltl.schedule import ScheduleParams, order_windows
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    df["load_date"] = _dt.date(2026, 11, 2)
    df["unload_date"] = _dt.date(2026, 11, 6)
    df["load_from"], df["load_to"] = pd.Timestamp("2026-11-02 06:00"), pd.Timestamp("2026-11-02 18:00")
    df["unload_from"], df["unload_to"] = pd.Timestamp("2026-11-03 06:00"), pd.Timestamp("2026-11-10 18:00")
    p = ScheduleParams()

    def seqs(d, **kw):
        v, _ = find_best_combinations(d, CostParams(), OptimizerParams(max_detour_km=800),
                                      time_ctx=TimeCtx(p, order_windows(d, p)), **kw)
        return [[(s.order_id, s.kind) for s in x.stops] for x in v]

    assert seqs(df)[0] == [("B", "L"), ("A", "L"), ("A", "U"), ("B", "U")]            # najkrótsza kolejność mieści się w oknach
    a_first = df.copy()
    a_first["load_from"] = [pd.Timestamp("2026-11-02 06:00"), pd.Timestamp("2026-11-02 13:00")]
    a_first["load_to"] = [pd.Timestamp("2026-11-02 08:00"), pd.Timestamp("2026-11-02 18:00")]
    assert seqs(a_first)[0][:2] == [("A", "L"), ("B", "L")]                            # okna wymuszają A przed B
    b_first = df.copy()
    b_first["load_from"] = [pd.Timestamp("2026-11-02 13:00"), pd.Timestamp("2026-11-02 06:00")]
    b_first["load_to"] = [pd.Timestamp("2026-11-02 18:00"), pd.Timestamp("2026-11-02 08:00")]
    assert seqs(b_first)[0][:2] == [("B", "L"), ("A", "L")]
    both_early = df.copy()
    both_early["load_to"] = pd.Timestamp("2026-11-02 07:00")                          # dwa załadunki 300 km od siebie w godzinę
    assert seqs(both_early) == []
    tight = df.copy()
    tight["unload_to"] = [pd.Timestamp("2026-11-10 18:00"), pd.Timestamp("2026-11-03 18:00")]   # B rozładunek dzień po załadunku (>1000 km)
    assert seqs(tight) == []
    # bez okien (wyłączone w ustawieniach) ta sama para jest dozwolona
    off = TimeCtx(ScheduleParams(enabled=False), order_windows(tight, p))
    assert find_best_combinations(tight, CostParams(), OptimizerParams(max_detour_km=800), time_ctx=off)[0]
    # punkt dodatkowy trafia w miejsce, które mieści się w oknach; start pojazdu liczy się do harmonogramu
    from ltl.optimizer import Stop
    on_way = Stop("P1", "W", "DE", "50667", "Kolonia", 50.94, 6.96)
    assert any(k == "W" for _, k in sum(seqs(df, waypoints=(on_way,)), []))
    far_start = Stop("START", "S", "ES", "28001", "", 40.4, -3.7)
    assert seqs(df, origin=far_start)                                                 # start automatyczny: pojazd ruszy odpowiednio wcześniej
    fixed = ScheduleParams(start_at=pd.Timestamp("2026-11-02 06:00").to_pydatetime())  # a przy stałym starcie o 6:00 z Madrytu nie zdąży
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), origin=far_start,
                                  time_ctx=TimeCtx(fixed, order_windows(df, fixed)))
    assert v == []


def test_idle_days_waiting_for_windows_cost_money():
    import datetime as _dt
    from ltl.optimizer import TimeCtx, Stop
    from ltl.route_edit import evaluate_route, route_for_variant
    from ltl.routing import TruckProfile
    from ltl.schedule import ScheduleParams, order_windows
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    df["load_date"] = _dt.date(2026, 11, 2)
    df["unload_date"] = _dt.date(2026, 11, 6)
    df["load_from"], df["load_to"] = pd.Timestamp("2026-11-02 06:00"), pd.Timestamp("2026-11-02 18:00")
    df["unload_from"], df["unload_to"] = pd.Timestamp("2026-11-12 06:00"), pd.Timestamp("2026-11-20 18:00")   # okno otwiera się dopiero 12.11
    for charge in (True, False):
        p = ScheduleParams(charge_idle_days=charge)
        ctx = TimeCtx(p, order_windows(df, p))
        v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), time_ctx=ctx)
        r = route_for_variant(v[0], [], TruckProfile(), "none", "", "", 65.0)
        ev = evaluate_route(v[0], r, CostParams(), ctx)
        assert ev["schedule"].wait_h > 24                                   # pojazd czeka na otwarcie okna rozładunku
        if charge:
            assert ev["idle_days"] >= 1 and ev["idle_cost"] == ev["idle_days"] * 300.0
            charged, idle_cost = ev["profit"], ev["idle_cost"]
        else:
            assert ev["idle_cost"] == 0
            free = ev["profit"]
    assert charged < free and abs((free - charged) - idle_cost) < 1e-6              # różnica to dokładnie koszt dni czekania


def test_idle_days_are_charged_only_when_time_windows_are_on():
    """Bez okien czasowych dni czekania nie wchodzą do kosztów (tak mówi ustawienie), z oknami - tak; dni na trasie nie są nigdy mniejsze od zapłaconych."""
    import datetime as _dt
    import math as _m
    from ltl.optimizer import TimeCtx
    from ltl.route_edit import evaluate_route, route_for_variant
    from ltl.routing import TruckProfile
    from ltl.schedule import ScheduleParams, order_windows
    rows = [("A", 52.5, 13.4, 48.9, 2.35, 6.0, 10, 1500), ("B", 52.4, 16.9, 45.7, 4.8, 6.0, 10, 1500)]
    df = _orders(rows)
    df["load_date"] = _dt.date(2026, 11, 2)
    df["unload_date"] = _dt.date(2026, 11, 6)
    df["load_from"], df["load_to"] = pd.Timestamp("2026-11-02 06:00"), pd.Timestamp("2026-11-02 18:00")
    df["unload_from"], df["unload_to"] = pd.Timestamp("2026-11-12 06:00"), pd.Timestamp("2026-11-20 18:00")
    base = ScheduleParams(charge_idle_days=True)
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), time_ctx=TimeCtx(base, order_windows(df, base)))
    r = route_for_variant(v[0], [], TruckProfile(), "none", "", "", 65.0)
    out = {}
    for enabled in (True, False):
        p = ScheduleParams(enabled=enabled, charge_idle_days=True)
        out[enabled] = evaluate_route(v[0], r, CostParams(), TimeCtx(p, order_windows(df, p)))
    on, off = out[True], out[False]
    assert on["idle_days"] >= 1 and on["idle_cost"] == on["idle_days"] * 300.0                  # okna włączone: czekanie kosztuje
    assert off["idle_days"] == 0 and off["idle_cost"] == 0 and off["route_days"] == off["days"]   # okna wyłączone: dni liczone prosto
    assert abs((off["profit"] - on["profit"]) - on["idle_cost"]) < 1e-6
    cal = _m.ceil(on["schedule"].total_h / 24.0 - 1e-9)
    assert on["route_days"] == max(on["days"], cal) == on["days"] + on["idle_days"]                # dni zapłacone + dni czekania
    assert off["schedule"].total_h > 0 and off["route_days"] >= off["days"]


def test_route_days_never_below_paid_days_when_schedule_is_shorter():
    """Harmonogram z odpoczynkiem 11 h po 9 h pracy mieści 4 doby pracy w 3 dobach kalendarzowych - arkusz nie może pokazać mniej dni niż zapłacono."""
    from ltl.optimizer import TimeCtx
    from ltl.route_edit import evaluate_route, route_for_variant
    from ltl.routing import TruckProfile
    from ltl.schedule import ScheduleParams, order_windows
    rows = [("A", 52.52, 13.40, 48.86, 2.35, 6.0, 10, 1500), ("B", 51.34, 12.37, 48.27, 2.70, 5.0, 8, 1200)]
    df = _orders(rows)
    p = ScheduleParams(enabled=True)
    v, _ = find_best_combinations(df, CostParams(), OptimizerParams(max_detour_km=800), time_ctx=TimeCtx(p, order_windows(df, p)))
    r = route_for_variant(v[0], [], TruckProfile(), "none", "", "", 65.0)
    ev = evaluate_route(v[0], r, CostParams(), TimeCtx(p, order_windows(df, p)))
    assert ev["route_days"] >= ev["days"] and ev["schedule"].total_h > 0


# ----------------------------------------------------------------- workspace
def _wo(i, ldm=4.0, w=5.0, price=500.0, sp="62-800", ep="75001", lat=52.0, lon=17.0):
    return {"id": i, "client": "K", "start_country": "pl", "start_postal": sp, "start_city": "A",
            "end_country": "fr", "end_postal": ep, "end_city": "B", "start_lat": lat, "start_lon": lon,
            "end_lat": 48.85, "end_lon": 2.35, "ldm": ldm, "weight_t": w, "price_eur": price,
            "load_date": "2026-12-01", "unload_date": "2026-12-03"}


def test_add_orders_keeps_given_stop_sequence_and_ignores_invalid_ones():
    from ltl import workspace as ws
    stops = lambda p: [(x["kind"], x["order_id"]) for x in p["stops"]]
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B")])
    assert stops(p) == [("L", "A"), ("U", "A"), ("L", "B"), ("U", "B")]                       # domyślnie: zlecenia jedno po drugim
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B")], [("L", "A"), ("L", "B"), ("U", "B"), ("U", "A")])    # kolejność wariantu z Symulatora
    assert stops(p) == [("L", "A"), ("L", "B"), ("U", "B"), ("U", "A")]
    p = ws.new_plan()
    ws.add_orders(p, [_wo("X")])
    ws.add_orders(p, [_wo("A"), _wo("B")], [("L", "A"), ("L", "B"), ("U", "A"), ("U", "B"), ("L", "X")])   # obce numery pomijamy
    assert stops(p) == [("L", "X"), ("U", "X"), ("L", "A"), ("L", "B"), ("U", "A"), ("U", "B")]
    for bad in ([("U", "A"), ("L", "A"), ("L", "B"), ("U", "B")],          # rozładunek przed załadunkiem
                [("L", "A"), ("L", "B"), ("U", "B")],                       # brak rozładunku A
                [("L", "A"), ("L", "A"), ("U", "A"), ("U", "B"), ("L", "B")],  # powtórzony załadunek
                [("W", "A"), ("L", "B"), ("U", "B")]):                      # obcy rodzaj przystanku
        p = ws.new_plan()
        ws.add_orders(p, [_wo("A"), _wo("B")], bad)
        assert stops(p) == [("L", "A"), ("U", "A"), ("L", "B"), ("U", "B")], bad


def test_workspace_plan_edit_and_validate():
    from ltl import workspace as ws
    p = ws.new_plan("t")
    assert ws.add_orders(p, [_wo("A"), _wo("B"), _wo("A")]) == ["A", "B"]       # duplikat numeru pominięty
    assert [(s["kind"], s["order_id"]) for s in p["stops"]] == [("L", "A"), ("U", "A"), ("L", "B"), ("U", "B")]
    assert ws.validate(p) == []
    ws.reorder(p, [0, 2, 1, 3])                                                  # L A, L B, U A, U B
    assert ws.validate(p) == [] and ws.peaks(p) == (8.0, 10.0)
    ws.reorder(p, [2, 0, 1, 3])                                                  # U A przed L A
    assert any("rozładunek jest przed załadunkiem" in x for x in ws.validate(p))
    p2 = ws.new_plan()
    ws.add_orders(p2, [_wo("X", ldm=9.0), _wo("Y", ldm=9.0)])
    ws.reorder(p2, [0, 2, 1, 3])
    assert any("Przeładowanie" in x for x in ws.validate(p2, max_ldm=13.6))
    assert not any("Przeładowanie" in x for x in ws.validate(p2, max_ldm=20))


def test_workspace_waypoints_and_removal():
    from ltl import workspace as ws
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B")])
    w1 = ws.add_waypoint(p, "de", "10115", "Berlin", 52.5, 13.4, "magazyn", position=2)
    w2 = ws.add_waypoint(p, "pl", "00-001", "", 52.2, 21.0)
    assert (w1, w2) == ("P1", "P2") and p["stops"][2]["order_id"] == "P1"
    ws.remove_stop(p, 2)                                                         # punkt dodatkowy znika sam
    assert [s["order_id"] for s in p["stops"] if s["kind"] == "W"] == ["P2"] and len(p["orders"]) == 2
    ws.remove_stop(p, 0)                                                         # załadunek A = usunięcie zlecenia A
    assert ws.order_ids(p) == ["B"] and all(s.get("order_id") != "A" for s in p["stops"])


def test_workspace_update_orders_geocodes_changes():
    from ltl import workspace as ws
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B")])
    calls = []
    rows = [dict(p["orders"][0], end_postal="69001"), _wo("C", ep="10115")]
    res = ws.update_orders(p, rows, geocode=lambda c, pc: (calls.append((c, pc)), (1.0, 2.0))[1])
    assert res["added"] == ["C"] and res["removed"] == ["B"] and "A" in res["relocated"]
    assert ("FR", "69001") in calls and ("FR", "10115") in calls
    assert ws.order_ids(p) == ["A", "C"]
    assert [(s["kind"], s["order_id"]) for s in p["stops"]] == [("L", "A"), ("U", "A"), ("L", "C"), ("U", "C")]


def test_workspace_variant_and_roundtrip():
    from ltl import workspace as ws
    from ltl.costs import CostParams
    from ltl.optimizer import Stop
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A")])
    v = ws.to_variant(p, Stop("START", "S", "PL", "62-800", "", 52.0, 17.0), CostParams())
    assert [s.kind for s in v.stops] == ["S", "L", "U"] and v.revenue == 500.0 and v.total_km > 1000
    assert ws.to_variant(ws.new_plan(), None, CostParams()) is None
    frame = ws.orders_frame(p)
    assert frame.loc[0, "id"] == "A" and frame.loc[0, "load_date"].isoformat() == "2026-12-01"
    back = ws.from_variant(v, frame)
    assert ws.order_ids(back) == ["A"] and [s["kind"] for s in back["stops"]] == ["L", "U"]


def test_trans_card_payment_term_is_read_and_other_layouts_are_unaffected():
    """Karta Trans.eu ma termin płatności („60 dni” po cenie): parser go czyta (do formularza „Dodaj zlecenie”); układ Timocom go nie ma."""
    from ltl.parsers import parse_orders, parse_raw
    raw = parse_raw(CARDS)
    assert [o.pay_term_days for o in raw[:6]] == [60, 45, 60, 60, 60, 45] and sum(o.pay_term_days is not None for o in raw) == 39
    assert all(o.pay_term_days is None for o in parse_raw("FR 77140 Nemours\tGB G1 1 Glasgow\t07.10\t22,00\t13,60\t1176 km\t2500,00 EUR\tOptima"))
    assert len(parse_orders(CARDS)) == 43                                                       # dodatkowe pole nie zmienia tabeli ofert


def test_variant_orders_are_listed_in_loading_order_and_steps_are_numbered_from_the_start_marker():
    """Zlecenia wariantu w interfejsie idą w kolejności załadunków (nie numerów), a w „Przebiegu krok po kroku” start ma „S”, dalej 1, 2, 3…"""
    from ltl.optimizer import Stop, Variant
    from ltl.ranking import ranked_to_frame
    from ltl.routing import Leg, RouteResult
    from ltl.variant_detail import order_table, stop_table
    stops = [Stop("START", "S", "PL", "62-800", "Kalisz", 51.9, 18.1),
             Stop("B", "L", "DE", "20095", "", 53.5, 10.0), Stop("A", "L", "DE", "10115", "", 52.5, 13.4),
             Stop("W1", "W", "FR", "75001", "Paryż", 48.8, 2.3),
             Stop("A", "U", "FR", "69001", "", 45.7, 4.8), Stop("B", "U", "FR", "13001", "", 43.3, 5.4)]
    v = Variant(order_ids=["A", "B"], stops=stops, revenue=2000.0, cost={}, profit=100.0, total_km=2500.0, loaded_km=2000.0, empty_km=500.0,
                detour_km=0.0, days=3.0, drive_h=30.0)
    assert v.loading_order() == ["B", "A"] and v.order_ids == ["A", "B"]                       # klucz i order_ids bez zmian, pokazujemy wg załadunków
    orders = pd.DataFrame([dict(id=i, ldm=3.0, weight_t=4.0, client=f"K{i}", price_eur=1000.0, distance_km=900.0, distance_est_km=900.0,
                                start_country="DE", start_postal="20095", start_city="", end_country="FR", end_postal="75001", end_city="",
                                load_date=None, unload_date=None) for i in ("A", "B")])
    assert order_table(v, orders)["Zlecenie"].tolist() == ["B", "A"]
    route = RouteResult(legs=[Leg(km=100.0 * (i + 1), hours=1.5, shape=[], maneuvers=[]) for i in range(len(stops) - 1)], provider="test", is_real=True)
    steps = stop_table(v, route, orders)
    assert steps["Krok"].tolist() == ["S", "1", "2", "3", "4", "5"] and steps["Operacja"].iloc[0].endswith("Start pojazdu")
    clients = {"A": "KA", "B": "KB"}
    row = ranked_to_frame([type("R", (), {"variant": v, "ev": {"profit": 1.0, "days": 3.0, "revenue": 2000.0, "total": 1900.0, "total_km": 2500.0, "empty_km": 500.0,
                                                          "loaded_km": 2000.0, "fuel": 1.0, "tolls": 1.0, "labor": 1.0, "crossings": []}, "route": route})()], clients).iloc[0]
    assert row["Zlecenia"] == "B + A" and row["Zleceniodawcy"] == "KB, KA"


def test_variant_start_point_and_departure_go_to_the_plan_when_sent_to_the_calculator():
    """Wariant z ustalonym punktem początkowym (przystanek S) trafia do Kalkulatora z tym samym własnym startem; ręczna data wyjazdu też.
    Wariant bez punktu początkowego nie dostaje własnego startu (start liczy Kalkulator: koniec poprzedniej trasy albo baza)."""
    from datetime import datetime
    from ltl import workspace as ws
    from ltl.costs import CostParams
    from ltl.optimizer import Stop
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A")])
    frame = ws.orders_frame(p)
    v = ws.to_variant(p, Stop("START", "S", "pl", "62-800", "Kalisz", 51.9, 18.1), CostParams())
    assert ws.start_of_variant(v) == {"country": "PL", "postal": "62-800", "city": "Kalisz", "lat": 51.9, "lon": 18.1}
    plan = ws.from_variant(v, frame, start_at=datetime(2026, 12, 3, 6, 0))
    assert plan["start"] == {"country": "PL", "postal": "62-800", "city": "Kalisz", "lat": 51.9, "lon": 18.1} and plan["start_base"] is False
    assert plan["start_at"] == "2026-12-03T06:00" and [s["kind"] for s in plan["stops"]] == ["L", "U"]       # przystanek S nie wchodzi do punktów trasy
    assert ws.from_variant(v, frame)["start_at"] is None                                                    # bez ręcznej daty: wyjazd automatyczny
    assert ws.from_variant(v, frame, start_at="2026-12-04T07:30")["start_at"] == "2026-12-04T07:30"
    no_start = ws.to_variant(p, None, CostParams())
    plan = ws.from_variant(no_start, frame, start_at=datetime(2026, 12, 3, 6, 0))
    assert ws.start_of_variant(no_start) is None and not plan.get("start") and not plan.get("start_at")   # bez punktu początkowego nic nie przenosimy
    q = ws.new_plan()                                                                                       # apply_start: zmiana punktu czyści punkty pośrednie pierwszego odcinka
    q["vias"] = [{"leg": 0, "lat": 1.0, "lon": 2.0}, {"leg": 2, "lat": 3.0, "lon": 4.0}]
    ws.apply_start(q, {"country": "DE", "postal": "10115", "city": "", "lat": 52.5, "lon": 13.4}, False, "2026-12-01T05:00")
    assert [x["leg"] for x in q["vias"]] == [2] and q["start_at"] == "2026-12-01T05:00"


def test_store_vehicles_and_plans_with_conflicts(tmp_path):
    from ltl.storage import NameExists, PlanConflict, Store
    s = Store(tmp_path / "w.db")
    v = s.save_vehicle(name="WX 111", start_country="pl", start_postal="62-800", max_ldm=13.6)
    s.save_vehicle(name="WX 222")
    with __import__("pytest").raises(NameExists):
        s.save_vehicle(name="WX 111")
    assert list(s.vehicles()["name"]) == ["WX 111", "WX 222"]
    # praca osobista: każdy użytkownik ma własny plan; grupowa: wspólny
    assert s.save_plan("personal", "ala", v, {"orders": [1]}, 0, "ala") == 1
    assert s.get_plan("personal", "ola", v) is None and s.get_plan("personal", "ala", v)["version"] == 1
    assert s.save_plan("group", "", v, {"orders": [1, 2]}, 0, "ala") == 1
    with __import__("pytest").raises(PlanConflict) as ei:                        # druga osoba nie zna wersji 1
        s.save_plan("group", "", v, {"orders": []}, 0, "ola")
    assert ei.value.current["updated_by"] == "ala"
    assert s.save_plan("group", "", v, {"orders": [1, 2, 3]}, 1, "ola") == 2
    assert s.plans_overview("group", "")[v]["n_orders"] == 3
    s.retire_vehicle(v)
    assert list(s.vehicles()["name"]) == ["WX 222"] and s.get_plan("group", "", v) is not None
    s.delete_vehicle(v)
    assert s.get_plan("group", "", v) is None


def test_workspace_stop_edits_and_orders_update():
    from ltl import workspace as ws
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B"), _wo("C")])
    ws.add_waypoint(p, "de", "10115", "Berlin", 52.5, 13.4, "x")
    # przestawienie: C na początek (numer 0), usunięcie punktu dodatkowego i zlecenia B
    nums = [2, 3, 4, 5, 0, 0.5, 6]
    dels = [False, False, True, False, False, False, True]
    dropped = ws.apply_stop_edits(p, nums, dels, [None] * 7)
    assert dropped == {"B"} and ws.order_ids(p) == ["A", "C"]
    assert [(s["kind"], s["order_id"]) for s in p["stops"]] == [("L", "C"), ("U", "C"), ("L", "A"), ("U", "A")]
    # aktualizacja zleceń (jak z edycji w interfejsie): zmiana ceny, nowe zlecenie bez numeru, usunięte zlecenie C
    a_row = dict(p["orders"][0], price_eur=999.0)
    new_row = dict(_wo("M1"), client="Nowy", start_country="PL", start_postal="00-001", start_lat=None, start_lon=None,
                   end_country="DE", end_postal="10115", end_lat=None, end_lon=None, ldm=3.0, weight_t=4.0, price_eur=700.0)
    res = ws.update_orders(p, [a_row, new_row], geocode=lambda c, pc: (50.0, 10.0))
    assert res["added"] == ["M1"] and res["removed"] == ["C"] and ws.order_ids(p) == ["A", "M1"]
    assert p["orders"][0]["price_eur"] == 999.0 and p["orders"][0]["start_lat"] == 52.0     # istniejące współrzędne zachowane
    assert p["orders"][1]["start_lat"] == 50.0 and p["orders"][1]["client"] == "Nowy"


def test_workspace_live_edit_detection_and_blank_location():
    from ltl import workspace as ws
    p = ws.new_plan()
    ws.add_orders(p, [_wo("A"), _wo("B")])
    same = [dict(o) for o in p["orders"]]
    assert not ws.orders_differ(p, same)                                         # brak zmian = brak zapisu
    assert ws.orders_differ(p, [dict(same[0], price_eur=1.0), same[1]])           # zmiana ceny
    assert ws.orders_differ(p, same[:1])                                          # usunięty wiersz
    partial = {"id": "N", "start_country": "PL", "start_postal": "00-001"}        # niepełny nowy wiersz: jeszcze nie liczymy
    assert not ws.orders_differ(p, same + [partial])
    full = {**_wo("N"), "start_lat": None, "end_lat": None}
    assert ws.orders_differ(p, same + [full])
    # kasowanie kodu czyści współrzędne (stara lokalizacja nie może zostać)
    res = ws.update_orders(p, [dict(same[0], end_postal=""), same[1]], geocode=lambda c, pc: (1.0, 2.0))
    assert p["orders"][0]["end_lat"] is None and any("nie ustalono położenia" in x for x in ws.validate(p))
    # edycje kolejności
    q = ws.new_plan()
    ws.add_orders(q, [_wo("A"), _wo("B")])
    assert not ws.stop_edits_pending(q, [1, 2, 3, 4], [False] * 4, [None] * 4)
    assert ws.stop_edits_pending(q, [1, 3, 2, 4], [False] * 4, [None] * 4)
    assert ws.stop_edits_pending(q, [1, 2, 3, 4], [False, False, True, False], [None] * 4)


# ------------------------------------------------- dopisywanie ofert i wczytywanie eksportu historii
def test_history_export_csv_roundtrip(tmp_path):
    from ltl.ingest import parse_sources_report, read_source
    from ltl.sample import SAMPLE_TEXT
    from ltl.storage import Store
    orders, _ = parse_sources_report([("p", SAMPLE_TEXT)])
    st_ = Store(tmp_path / "h.db")
    st_.record_offers(orders)
    exported = st_.query_history(limit=1000).to_csv(index=False, sep=";").encode("utf-8-sig")   # jak „Pobierz CSV”
    frame = read_source("historia_ofert.csv", exported)
    assert not isinstance(frame, str) and len(frame) == len(orders)
    back, rep = parse_sources_report([("historia_ofert.csv", frame)])
    assert len(back) == len(orders) and rep[0]["found"] == len(orders)
    key = ["start_country", "start_postal", "end_country", "end_postal", "ldm", "weight_t"]
    assert sorted(map(tuple, back[key].astype(str).values)) == sorted(map(tuple, orders[key].astype(str).values))
    assert (back["vehicles"] == orders["vehicles"]).all() or set(back["vehicles"]) <= set(orders["vehicles"]) | {""}
    # zwykły plik z nagłówkami po polsku nadal idzie przez parser tekstowy
    assert isinstance(read_source("o.csv", "Załadunek;Rozładunek;Data;Waga;LDM;Cena\nDE 20095;PL 00-001;2026-12-01;5;4;900\n".encode()), str)


def test_history_keeps_load_windows_in_export_and_fills_old_entries(tmp_path):
    """Historia zapisuje okna załadunku i rozładunku z oferty: są w eksporcie CSV i wracają po ponownym wczytaniu pliku (okna wchodzą w reguły duplikatów)."""
    from ltl.ingest import parse_sources_report, read_source
    from ltl.sample import SAMPLE_TEXT
    from ltl.storage import Store
    orders, _ = parse_sources_report([("p", SAMPLE_TEXT)])
    orders = orders.iloc[:3].copy()
    orders["load_date"] = [pd.Timestamp("2026-12-16").date()] * 2 + [pd.Timestamp("2026-12-17").date()]                  # okno musi pasować do daty (inaczej sync_windows je czyści)
    orders["unload_date"] = [pd.Timestamp("2026-12-17").date(), pd.Timestamp("2026-12-19").date(), pd.Timestamp("2026-12-18").date()]
    orders["load_from"] = pd.to_datetime(["2026-12-16 06:00:00", "2026-12-16 00:00:00", None])
    orders["load_to"] = pd.to_datetime(["2026-12-16 14:00:00", "2026-12-18 23:59:59", None])
    orders["unload_from"] = pd.to_datetime([None, "2026-12-19 08:00:00", None])
    orders["unload_to"] = pd.to_datetime([None, "2026-12-19 12:00:00", None])
    st_ = Store(tmp_path / "w.db")
    st_.record_offers(orders.assign(load_from=pd.NaT, load_to=pd.NaT, unload_from=pd.NaT, unload_to=pd.NaT))           # stary wpis: bez okien
    first = st_.query_history(limit=100)
    assert first[["load_from", "load_to", "unload_from", "unload_to"]].isna().all().all()
    res = st_.record_offers(orders)                                                                                # ta sama oferta widziana ponownie z oknami
    assert res == {"new": 0, "repeated": 3}
    h = st_.query_history(limit=100).sort_values("id").reset_index(drop=True)
    assert h.loc[0, "load_from"] == pd.Timestamp("2026-12-16 06:00") and h.loc[1, "load_to"] == pd.Timestamp("2026-12-18 23:59:59") and pd.isna(h.loc[2, "load_from"])
    assert h.loc[1, "unload_from"] == pd.Timestamp("2026-12-19 08:00")
    st_.record_offers(orders.assign(load_to=pd.Timestamp("2027-01-01")))                                           # kolejne widzenie nie nadpisuje zapisanych okien, tylko uzupełnia brakujące
    again = st_.query_history(limit=100).sort_values("id").reset_index(drop=True)
    assert again.loc[0, "load_to"] == pd.Timestamp("2026-12-16 14:00") and again.loc[2, "load_to"] == pd.Timestamp("2027-01-01")
    exported = st_.query_history(limit=100).to_csv(index=False, sep=";").encode("utf-8-sig")                       # „Pobierz CSV”
    assert b"load_from" in exported.split(b"\n")[0]
    back = read_source("historia_ofert.csv", exported)
    assert not isinstance(back, str) and len(back) == 3
    by_start = back.sort_values("id").reset_index(drop=True)
    assert sorted(back["load_from"].dropna()) == [pd.Timestamp("2026-12-16 00:00"), pd.Timestamp("2026-12-16 06:00")]
    assert sorted(back["load_to"].dropna())[:2] == [pd.Timestamp("2026-12-16 14:00"), pd.Timestamp("2026-12-18 23:59:59")] and len(by_start) == 3


def test_append_orders_keeps_edits_dedupes_and_numbers():
    from ltl.ingest import append_orders, parse_sources_report
    from ltl.sample import SAMPLE_TEXT
    old, _ = parse_sources_report([("p", SAMPLE_TEXT)])
    old = old.copy()
    old.loc[0, "price_eur"] = 1234.0                              # ręczna poprawka musi zostać
    n = len(old)
    combined, st_ = append_orders(old, old.copy())                # te same oferty drugi raz = wszystkie powtórzenia
    assert len(combined) == n and st_ == {"added": 0, "duplicates": n} and combined.loc[0, "price_eur"] == 1234.0
    extra = old.iloc[:2].copy()
    extra["start_postal"] = ["99999", "88888"]                    # naprawdę nowe oferty
    combined, st_ = append_orders(old, extra)
    assert len(combined) == n + 2 and st_["added"] == 2
    assert combined["id"].is_unique and list(combined["id"][:n]) == list(old["id"])
    assert all(i[0] == old["id"].iloc[0][0] for i in combined["id"][n:])        # kolejne numery tego samego źródła
    only_new, st2 = append_orders(None, extra)                    # brak starych = po prostu nowe
    assert len(only_new) == 2 and st2["added"] == 2


def test_geo_duplicates_same_map_point():
    import pandas as pd
    from ltl.duplicates import DupParams, find_geo_duplicates

    def row(i, sp, slat, slon, ep, elat, elon, ldm=4.0, w=5.0, geo="online", date="2026-12-01", price=500.0):
        return {"id": i, "start_country": "FR", "start_postal": sp, "end_country": "DE", "end_postal": ep,
                "start_lat": slat, "start_lon": slon, "end_lat": elat, "end_lon": elon, "weight_t": w, "ldm": ldm,
                "load_date": date, "start_geo": geo, "end_geo": geo, "price_eur": price}
    df = pd.DataFrame([
        row("A", "75001", 48.860, 2.340, "10115", 52.53, 13.38, price=400),
        row("B", "75002", 48.865, 2.343, "10117", 52.52, 13.39, price=900),      # ten sam punkt (<3 km), inne kody
        row("C", "69001", 45.76, 4.83, "10115", 52.53, 13.38),                    # inny punkt załadunku
        row("D", "75003", 48.862, 2.341, "10115", 52.53, 13.38, ldm=9.0),         # inny LDM, ale te same punkty = duplikat
        row("E", "75004", 48.861, 2.342, "10115", 52.53, 13.38, geo="kraj"),      # nie zlokalizowano - środek kraju
    ])
    prio = pd.Series([1.0, 2.0, 1.0, 1.0, 1.0], index=df.index)
    dup = find_geo_duplicates(df, prio, DupParams(geo_radius_km=3.0))
    assert dup == {0: "B", 3: "B"}                                                # zostaje droższa oferta B (LDM bez znaczenia)
    assert find_geo_duplicates(df, prio, DupParams(geo_radius_km=0.0)) == {}      # wyłączone
    far = df.copy(); far.loc[1, ["start_lat", "start_lon"]] = [49.5, 2.3]         # >3 km od A
    assert find_geo_duplicates(far, prio, DupParams(geo_radius_km=3.0)) == {3: "A"}   # B daleko; zostaje para A~D
    other_date = df.copy(); other_date.loc[1, "load_date"] = "2026-12-05"
    assert find_geo_duplicates(other_date, prio, DupParams(geo_radius_km=3.0)) == {3: "A"}


# ------------------------------------------------------------ geokodowanie kodów pocztowych (odporność)
def test_postal_candidates_cover_country_formats():
    from ltl.geo import postal_candidates as pc
    assert pc("NL", "4611 AA") == ["4611AA", "4611"] and pc("NL", "4611") == ["4611"]
    assert pc("PL", "62800")[0] == "62-800" and "62800" in pc("PL", "62800") and pc("PL", " 62 800")[0] == "62-800"
    assert pc("CZ", "11000")[0] == "110 00" and "11000" in pc("CZ", "11000")
    assert pc("GB", "NN11 4") == ["NN11"] and pc("GB", "SW1A 1AA") == ["SW1A"] and pc("GB", "G1 1") == ["G1"]
    assert pc("FR", "FR-75001") == ["75001"] and pc("LU", "L-1234") == ["1234"] and pc("IE", "D02 X285") == ["D02"]
    assert pc("PT", "4000-001") == ["4000-001", "4000"]


class _Resp:
    def __init__(self, body):
        self.b = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self.b


def _fake_net(monkeypatch, zip_known=None, mode=None, log=None):
    import json
    import urllib.error
    import urllib.request
    zip_known = zip_known or {}
    mode = mode if mode is not None else {"zip": "ok", "nom": "ok"}

    def fake(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        (log if log is not None else []).append(url)
        if "zippopotam" in url:
            if mode["zip"] == "down":
                raise urllib.error.URLError("timed out")
            code = urllib.request.unquote(url.rsplit("/", 1)[1])
            if code in zip_known:
                lat, lon = zip_known[code]
                return _Resp(json.dumps({"places": [{"latitude": str(lat), "longitude": str(lon)}]}).encode())
            raise urllib.error.HTTPError(url, 404, "nf", {}, None)
        if mode["nom"] == "down":
            raise urllib.error.URLError("down")
        return _Resp(b"[]")
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return mode


def test_geocoder_tries_code_variants(monkeypatch):
    from ltl.geo import Geocoder
    _fake_net(monkeypatch, zip_known={"4611": (51.49, 4.29), "110 00": (50.08, 14.43)})
    g = Geocoder(online=True, cache_path=None)
    assert g.locate("NL", "4611AA")[2] == "online"          # zippopotam zna tylko 4 cyfry
    assert g.locate("CZ", "11000")[2] == "online"           # wersja ze spacją
    assert g.locate("NL", "4611 AA")[2] == "cache"          # inny zapis tego samego kodu = ten sam wpis


def test_geocoder_network_errors_are_not_permanent(monkeypatch):
    from ltl.geo import Geocoder
    mode = _fake_net(monkeypatch, zip_known={"75001": (48.86, 2.34)})
    g = Geocoder(online=True, cache_path=None)
    g.locate("FR", "99999")                                  # jedna awaria sieci nie wyłącza usługi
    mode["zip"] = "down"
    g.locate("FR", "88888")
    assert g.online and g._service_ok("zippopotam")
    mode["zip"] = "ok"
    assert g.locate("FR", "75001")[2] == "online"
    mode["zip"] = "down"                                     # seria błędów wstrzymuje usługę, ale tylko na chwilę
    for c in ("11111", "22222", "33333"):
        g.locate("FR", c)
    assert not g._service_ok("zippopotam")
    g.reset_failures()
    assert g._service_ok("zippopotam")


def test_geocoder_paused_nominatim_is_not_queried_by_threads_waiting_in_the_queue(monkeypatch, tmp_path):
    """Równoległe liczenie tras: wątki czekające w kolejce do Nominatim po wstrzymaniu usługi nie wysyłają już zapytań (po 1,1 s każde, na próżno);
    zapis plików z kodami z wielu wątków naraz zostaje spójny."""
    import json
    import threading
    import time
    import urllib.request
    from ltl.geo import Geocoder
    g = Geocoder(online=True, cache_path=tmp_path / "geo.json")
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise AssertionError("usługa wstrzymana - nie wolno pytać")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    g._health["nominatim"][1] = time.monotonic() + 60
    t0 = time.monotonic()
    assert g._nominatim_query({"postalcode": "1", "countrycodes": "de"}) is None
    assert g._reverse_place(52.5, 13.4) is None
    assert not calls and time.monotonic() - t0 < 0.5
    for i in range(40):                                      # wiele wątków zapisuje cache naraz
        g._cache[f"DE|{i:05d}"] = [50.0 + i / 100, 10.0, "x"]
    g._dirty = True
    ths = [threading.Thread(target=g.save) for _ in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert len(json.loads((tmp_path / "geo.json").read_text())) == 40 and not list(tmp_path.glob("*.tmp"))


def test_geocoder_prefix_guess_miss_cache_manual_and_legacy(monkeypatch):
    from ltl.geo import Geocoder
    log = []
    _fake_net(monkeypatch, zip_known={}, log=log)
    g = Geocoder(online=True, cache_path=None)
    g._cache["FR|75001"] = [48.86, 2.34]
    g._cache["FR|75008"] = [48.87, 2.31]
    lat, lon, src = g.locate("FR", "75099")                  # nieznany, ale podobny do znanych (75…)
    assert src == "prefiks" and 48.8 < lat < 48.9
    assert g.locate("FR", "99999")[2] == "kraj"              # nic podobnego = środek kraju
    n = len(log)
    g.locate("FR", "99999")
    assert len(log) == n                                     # nieznany kod pamiętany: bez ponownego pytania sieci
    g.set_manual("FR", "99999", 45.0, 3.0)
    assert g.locate("FR", "99999")[:3] == (45.0, 3.0, "cache")
    g._cache["CZ|11000"] = [50.0, 14.0]                      # klucz ze starej wersji (kod bez spacji)
    assert g.locate("CZ", "110 00")[2] == "cache"
    off = Geocoder(online=False, cache_path=None)
    assert off.locate("DE", "20095")[2] == "kraj" and not off.nominatim_ok


def test_geocoder_nominatim_city_fallback(monkeypatch):
    from ltl.geo import Geocoder
    g = Geocoder(online=True, cache_path=None)
    monkeypatch.setattr(g, "_fetch", lambda c, code: None)
    monkeypatch.setattr(g, "_fetch_nominatim", lambda c, p: None)
    monkeypatch.setattr(g, "_fetch_nominatim_city", lambda c, p, city: (52.0, 21.0) if city == "Warszawa" else None)
    assert g.locate("PL", "00-001", "Warszawa")[2] == "online"
    assert g.locate("PL", "00-002", "")[2] == "prefiks"       # bez miasta, ale podobny do znanego kodu
    assert g.locate("DE", "20095", "")[2] == "kraj"


# ------------------------------------------- optymalizacja wydajności: wyniki muszą być identyczne jak we wzorcach
def _synthetic_orders(n, seed):
    import datetime as dt
    import numpy as np
    rng = np.random.default_rng(seed)
    base = dt.date(2026, 12, 1)
    rows = []
    for i in range(n):
        a = rng.uniform([44.0, 0.0], [54.0, 18.0])
        b = a + rng.uniform([-4.0, -5.0], [4.0, 6.0])
        rows.append({"id": f"T{i + 1}", "start_country": "FR", "start_postal": f"{10000 + i}", "start_city": "A",
                     "end_country": "DE", "end_postal": f"{20000 + i}", "end_city": "B",
                     "start_lat": a[0], "start_lon": a[1], "end_lat": b[0], "end_lon": b[1],
                     "ldm": float(rng.choice([0.5, 1.2, 2.0, 3.5, 5.0, 8.0, 13.6])), "weight_t": float(rng.choice([0.5, 2.0, 6.0, 12.0, 24.0])),
                     "price_eur": float(rng.integers(200, 2500)), "load_date": base + dt.timedelta(days=int(rng.integers(0, 4)))})
    return pd.DataFrame(rows)


def test_optimizer_matches_reference_implementation():
    import ref_optimizer as old
    from ltl import optimizer as new
    from ltl.optimizer import OptimizerParams, Stop
    origin = Stop("START", "S", "PL", "62-800", "", 52.0, 17.0)
    wp = (Stop("P1", "W", "DE", "10115", "Berlin", 52.52, 13.4),)

    def sig(vs):
        return [(tuple(v.order_ids), round(v.profit, 6), round(v.total_km, 6), [(s.kind, s.order_id) for s in v.stops]) for v in vs]
    for seed, kw, prm in ((1, {}, {}), (2, {"origin": origin}, {"max_detour_km": 150.0}),
                          (3, {"origin": origin, "waypoints": wp}, {"hard_cap_orders": 4}),
                          (4, {}, {"max_load_date_gap_days": None})):
        df = _synthetic_orders(60, seed)
        a, sa = old.find_best_combinations(df, CostParams(), OptimizerParams(top_n=15, **prm), **kw)
        b, sb = new.find_best_combinations(df, CostParams(), OptimizerParams(top_n=15, **prm), **kw)
        assert a and sig(a) == sig(b) and sa == sb, f"różnice dla ziarna {seed}"


def test_best_route_and_insert_match_reference_on_random_inputs():
    import random
    import numpy as np
    import ref_optimizer as old
    from ltl import optimizer as new
    from ltl.geo import road_distance_matrix
    random.seed(11)
    np.random.seed(11)
    for _ in range(600):
        n = random.randint(2, 8)
        D = road_distance_matrix(np.random.uniform(40, 55, 2 * n), np.random.uniform(-5, 20, 2 * n))
        ldm = np.random.choice([0.5, 2, 4, 6, 8, 10, 13.6], n).astype(float)
        wt = np.random.choice([1, 5, 12, 20, 24], n).astype(float)
        mx_l, mx_w = random.choice([13.6, 10.0]), random.choice([24.0, 15.0])
        d0 = None if random.random() < 0.5 else np.random.uniform(0, 500, 2 * n)
        forb = random.randint(0, 2 * n - 1)
        ok = None if random.random() < 0.6 else (lambda seq, f=forb: seq[-1] != f)
        idx = random.sample(range(n), min(random.choice([1, 2, 2, 3]), n))
        assert old._best_route(idx, D, ldm, wt, mx_l, mx_w, d0=d0, ok=ok) == new._best_route(idx, D, ldm, wt, mx_l, mx_w, d0=d0, ok=ok)
        base = random.sample(range(n), random.randint(1, n - 1))
        j = random.choice([x for x in range(n) if x not in base])
        r = old._best_route(sorted(base), D, ldm, wt, mx_l, mx_w)
        if r:
            assert old._insert(r[1], j, D, ldm, wt, mx_l, mx_w, ok) == new._insert(r[1], j, D.tolist(), ldm, wt, mx_l, mx_w, ok)


def test_merge_edits_matches_reference_implementation():
    from ltl.ingest import parse_sources_report
    import random
    import numpy as np
    import ref_ordertable as old
    from ltl.ordertable import merge_edits
    from ltl.sample import SAMPLE_TEXT
    work, _ = parse_sources_report([("p", SAMPLE_TEXT)])
    random.seed(5)
    for trial in range(40):
        ids = list(work["id"])
        view = random.sample(ids, random.randint(2, len(ids)))
        ed = work[work["id"].isin(view)].copy()
        for i in random.sample(list(ed.index), min(3, len(ed))):
            ed.loc[i, "price_eur"] = random.choice([100.0, np.nan, 555.5])
        ed = ed.drop(index=random.sample(list(ed.index), min(2, max(len(ed) - 1, 0))))      # zawsze coś zostaje
        for k in range(random.randint(0, 3)):
            r = ed.iloc[0].copy()
            r["id"] = None if k % 2 == 0 else f"X{k}{trial}"
            ed = pd.concat([ed, r.to_frame().T], ignore_index=True)
        if trial % 7 == 0 and len(ed):
            ed = pd.concat([ed, ed.iloc[[0]]], ignore_index=True)
        pd.testing.assert_frame_equal(old.merge_edits(work, view, ed).reset_index(drop=True),
                                      merge_edits(work, view, ed).reset_index(drop=True), check_dtype=False)


def test_sync_windows_and_duplicates_match_reference():
    import datetime as dt
    import random
    import ref_duplicates as dold
    import ref_schedule as sold
    from ltl.duplicates import DupParams, find_duplicates, find_geo_duplicates
    from ltl.schedule import sync_windows
    random.seed(3)
    base = dt.date(2026, 12, 1)
    for _ in range(80):
        rows = []
        for _i in range(random.randint(1, 25)):
            r = {}
            for side in ("load", "unload"):
                f = random.choice([pd.NaT, pd.Timestamp(base) + pd.Timedelta(days=random.randint(0, 4), hours=random.randint(0, 20))])
                r[f"{side}_date"] = random.choice([None, base + dt.timedelta(days=random.randint(0, 4))])
                r[f"{side}_from"] = f
                r[f"{side}_to"] = f + pd.Timedelta(hours=3) if f is not pd.NaT else pd.NaT
            rows.append(r)
        df = pd.DataFrame(rows)
        for c in ("load_from", "load_to", "unload_from", "unload_to"):
            df[c] = pd.to_datetime(df[c])
        pd.testing.assert_frame_equal(sold.sync_windows(df), sync_windows(df), check_dtype=False)
    from ltl.ingest import parse_sources_report
    from ltl.sample import SAMPLE_TEXT
    df, _ = parse_sources_report([("p", SAMPLE_TEXT)])
    extra = df.copy()
    extra["id"] = ["Z" + i for i in extra["id"]]
    extra["start_postal"] = extra["start_postal"].astype(str).str[:3] + "99"
    both = pd.concat([df, extra], ignore_index=True)
    prio = pd.Series(range(len(both)), index=both.index, dtype=float)
    # nowa reguła = stara przy nieskończonej tolerancji wagi i LDM (waga i LDM nie mają znaczenia)
    loose = dict(tolerance_pct=1e9, ldm_abs=1e9, weight_abs_t=1e9)
    legacy = dict(chain=False, city_match=False, date_windows=False)       # dawne, parami porównujące zasady = wzorzec z ref_duplicates
    for prm, old_prm in ((DupParams(**legacy), dold.DupParams(**loose)), (DupParams(prefix_len=4, **legacy), dold.DupParams(prefix_len=4, **loose))):
        assert dold.find_duplicates(both, prio, old_prm) == find_duplicates(both, prio, prm)
    g = both.assign(start_lat=48.0 + (both.index % 5) * 0.01, start_lon=2.0, end_lat=52.0, end_lon=13.0, start_geo="cache", end_geo="cache")
    for r in (3.0, 30.0):
        assert dold.find_geo_duplicates(g, prio, dold.DupParams(geo_radius_km=r, **loose)) == \
            find_geo_duplicates(g, prio, DupParams(geo_radius_km=r, **legacy))


def test_route_cache_is_bounded_and_dedupes_parallel_requests():
    import threading
    import time as _t
    from ltl import routing
    c = routing.LRUCache(3)
    for i in range(6):
        c[i] = i
    assert len(c) == 3 and 0 not in c and c.get(5) == 5
    calls = []

    def slow():
        calls.append(1)
        _t.sleep(0.15)
        return "leg"
    routing._LEG_CACHE.clear()
    out = []
    ts = [threading.Thread(target=lambda: out.append(routing._cached(("k", 1), slow))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == ["leg"] * 6 and len(calls) == 1            # sześć wątków, jedno zapytanie
    routing._LEG_CACHE.clear()


# ------------------------------------------------------------ formaty ustawień
def test_settings_sanitize_snapshot_and_store(tmp_path):
    from ltl import settings as cfg
    from ltl.storage import Store
    d = cfg.sanitize({"s_fuel": 99.0, "s_cons": "abc", "s_gap": 2.6, "s_win": "tak", "s_provider": "Nieznany",
                      "s_bodies": ["firanka", "kosmiczny"], "bzdura": 1, "origin_country": "DE",
                      cfg.RULES_KEY: [{"Kraj": "CH"}]}, ("firanka",), ("firanka", "mega"))
    assert d["s_fuel"] == 4.0                                   # poza zakresem -> przycięte
    assert d["s_cons"] == 27.0 and d["s_win"] is True           # błędny typ -> domyślne
    assert d["s_gap"] == 3 and isinstance(d["s_gap"], int)       # liczby całkowite zostają całkowite
    assert d["s_provider"] == cfg.PROVIDERS[0] and d["s_bodies"] == ["firanka"] and "bzdura" not in d
    assert d["origin_country"] == "DE" and d[cfg.RULES_KEY] == [{"Kraj": "CH"}]
    snap = cfg.snapshot({"s_speed": 70.0, "s_fuel": 1.8, "inne": 5}, [{"a": 1}])
    assert snap == {"s_speed": 70.0}                            # tylko znane klucze formatu; koszty i reguły są wspólne
    assert cfg.global_snapshot({"s_fuel": 1.8, "s_speed": 70.0, "inne": 5}, [{"a": 1}]) == {"s_fuel": 1.8, cfg.RULES_KEY: [{"a": 1}]}
    st_ = Store(tmp_path / "f.db")
    assert st_.list_formats() == [] and st_.get_format("Ania") is None
    st_.save_format("Ania", snap)
    st_.save_format("andrzej", {"s_speed": 60.0})
    st_.save_format("Ania", {"s_speed": 55.0})                  # nadpisanie tej samej nazwy
    assert st_.list_formats() == ["andrzej", "Ania"] and st_.get_format("Ania") == {"s_speed": 55.0}
    st_.delete_format("Ania")
    assert st_.list_formats() == ["andrzej"]


# ---------------------------------------------------------------- trasy, warianty i tabela w układzie arkusza
def _sheet_plan():
    from ltl import workspace as w
    p = w.new_plan()
    for i, (a, b, price, ld, ud) in enumerate([("GB", "DE", 1500, "2026-11-02", "2026-11-04"),
                                               ("GB", "NL", 1000, "2026-11-03", "2026-11-05")]):
        p["orders"].append(w.clean_order({"id": f"T{i}", "client": "abc", "start_country": a, "start_postal": "E1",
                                          "end_country": b, "end_postal": "1000", "ldm": 5, "weight_t": 8, "price_eur": price,
                                          "distance_km": 600 - 200 * i, "load_date": ld, "unload_date": ud, "pay_term_days": 30}))
        p["stops"] += [{"kind": "L", "order_id": f"T{i}"}, {"kind": "U", "order_id": f"T{i}"}]
    return p


def test_sheet_rows_sums_and_margins():
    from ltl import route_sheet as rs
    plan = _sheet_plan()
    ev = {"total": 1200.0, "profit": 1300.0, "fees": 100.0, "fuel": 500.0, "tolls": 300.0}
    route, orders, end = rs.build_sheet("TR-2026/11-0001", plan, ev, 1100, 5, {"place": "PL · Poznań", "date": None},
                                        lambda c, p: "Londyn")
    assert [o["Nr trasy/zlecenia"] for o in orders] == ["TR-2026/11-0001-01", "TR-2026/11-0001-02"]
    assert route["Frachty (€)"] == 2500 and route["LDM"] == 10 and route["Skąd"] == "PL · Poznań"
    assert route["Dokąd"] == "NL · Londyn" and end["date"].isoformat() == "2026-11-05"
    assert route["Koszt dzienny (€)"] == 240.0 and route["Stawka €/km"] == round(2500 / 1100, 2)
    # marża zlecenia liczona osobno: przychód minus km zlecenia po średniej stawce kosztów trasy (1200 € / 1100 km)
    assert orders[0]["Marża łącznie (€)"] == round(1500 - 1200 / 1100 * 600, 2)
    assert orders[1]["Marża łącznie (€)"] == round(1000 - 1200 / 1100 * 400, 2) and route["Marża łącznie (€)"] == 1300.0
    assert orders[0]["Marża €/km"] == round(orders[0]["Marża łącznie (€)"] / 600, 2)
    assert orders[0]["Płatność do"] == "04.12.2026" and orders[0]["Termin płatności"] == "30 dni"
    assert orders[0]["Skąd"] == "GB · Londyn" and orders[0]["Koszt razem (€)"] == round(1200 / 1100 * 600, 2)       # koszty zlecenia: udział wg km (patrz test niżej)
    assert not {"Status", "Tagi", "Odcinki", "Pojazd (zestaw)"} & set(rs.COLUMNS) and "Marża łącznie (€)" in rs.COLUMNS and "Kierowca" in rs.COLUMNS     # kierowca trasy: kolumna z listą rozwijanej


def test_order_rows_get_their_share_of_route_costs_consistent_with_order_margin():
    """Każde zlecenie ma koszty: udział kosztów trasy wg km zlecenia (km zlecenia / km trasy); marża zlecenia = łącznie - koszt razem."""
    from ltl import route_sheet as rs
    plan = _sheet_plan()                                                           # zlecenia 600 i 400 km, trasa 1100 km (100 km to puste przejazdy)
    ev = {"total": 1200.0, "profit": 1300.0, "fees": 100.0, "fuel": 500.0, "tolls": 300.0}
    route, orders, _ = rs.build_sheet("TR-1", plan, ev, 1100, 5, None)
    a, b = orders
    share_a, share_b = 600 / 1100, 400 / 1100
    assert a["Koszt razem (€)"] == round(1200 * share_a, 2) and b["Koszt razem (€)"] == round(1200 * share_b, 2)
    assert a["Paliwo (€)"] == round(500 * share_a, 2) and a["Opłaty drogowe (€)"] == round(300 * share_a, 2) and a["Prom/tunel (€)"] == round(100 * share_a, 2)
    assert abs(a["Łącznie (€)"] - a["Koszt razem (€)"] - a["Marża łącznie (€)"]) < 0.011                  # ta sama stawka kosztów co marża zlecenia
    assert abs(b["Łącznie (€)"] - b["Koszt razem (€)"] - b["Marża łącznie (€)"]) < 0.011
    assert a["Koszt dzienny (€)"] == round(a["Koszt razem (€)"] / a["Dni trasy"], 2)                      # koszt dzienny zlecenia = koszt / dni zlecenia
    assert a["Koszt razem (€)"] + b["Koszt razem (€)"] <= route["Koszt razem (€)"] + 0.011                 # reszta to puste km i dojazd (wiersz trasy liczy całość)
    assert route["Koszt razem (€)"] == 1200.0 and route["Paliwo (€)"] == 500.0                            # wiersz trasy bez zmian
    plan["orders"][0]["distance_km"] = 0                                                                  # brak km zlecenia (i współrzędnych) = brak udziału, bez błędu
    plan["orders"][0].update(start_lat=None, start_lon=None, end_lat=None, end_lon=None)
    _, orders, _ = rs.build_sheet("TR-1", plan, ev, 1100, 5, None)
    assert orders[0]["Koszt razem (€)"] is None and orders[0]["Paliwo (€)"] is None and orders[1]["Koszt razem (€)"] is not None
    _, orders, _ = rs.build_sheet("TR-1", plan, None, None, None, None)                                    # trasy nie da się policzyć: koszty puste
    assert all(o["Koszt razem (€)"] is None and o["Prom/tunel (€)"] is None for o in orders)


def test_sheet_edits_roundtrip_and_paid_sections():
    import copy
    from ltl import route_sheet as rs
    plan = _sheet_plan()
    route, orders, _ = rs.build_sheet("TR-1", plan, None, None, None, None)
    df = rs.sheet_frame(orders)
    assert not rs.apply_sheet_edits(copy.deepcopy(plan), df)                      # bez zmian = bez zapisu
    df.loc[0, ["Frachty (€)", "Płatność status", "Termin płatności", "Dyspozytor"]] = [1700, "opłacone", "45 dni", "Ala"]
    df.loc[1, "Płatność status"] = "nieznany"                                       # spoza listy = bez zmiany
    assert rs.apply_sheet_edits(plan, df)
    o = plan["orders"][0]
    assert (o["price_eur"], o["pay_status"], o["pay_term_days"], o["dispatcher"]) == (1700, "opłacone", 45, "Ala")
    assert plan["orders"][1]["pay_status"] == "nieopłacone"
    paid = rs.clean_paid_sections([{"kind": None, "name": "Dover-Calais", "cost_eur": 120}, {"kind": "Pociąg", "name": "", "cost_eur": None},
                                   {"kind": None, "name": None, "cost_eur": None}])
    assert paid == [{"kind": "Prom", "name": "Dover-Calais", "cost_eur": 120.0}, {"kind": "Pociąg", "name": "", "cost_eur": 0.0}]
    plan["paid_sections"] = paid
    assert rs.paid_total(plan) == 120.0


def test_store_routes_variants_numbering_and_migration(tmp_path):
    import sqlite3
    from ltl.storage import PlanConflict, Store
    path = str(tmp_path / "r.db")
    s = Store(path)
    v = s.save_vehicle(name="A")
    s.save_plan("group", "", v, {"orders": [{"id": "T1"}], "stops": []}, 0, "ala")
    with sqlite3.connect(path) as c:
        c.execute("DELETE FROM meta")                                               # baza sprzed migracji
    s = Store(path)
    [r1] = s.list_routes("group", "", v)
    assert r1["code"].endswith("-0001") and s.list_variants(r1["id"])[0]["n_orders"] == 1
    r2, var2 = s.create_route("group", "", v)
    assert s.list_routes("group", "", v)[-1]["code"].endswith("-0002")
    v2 = s.add_variant(r2, label="B")
    assert [x["label"] for x in s.list_variants(r2)] == ["Wariant 1", "B"]
    assert s.delete_variant(v2) and not s.delete_variant(var2)                       # ostatniego wariantu nie usuniemy
    assert s.save_variant(var2, {"orders": [1, 2]}, 1, "x") == 2
    with pytest.raises(PlanConflict):
        s.save_variant(var2, {}, 1, "y")
    s.move_route(r2, -1)
    assert [r["id"] for r in s.list_routes("group", "", v)] == [r2, r1["id"]]
    assert s.routes_overview("group", "")[v]["n_routes"] == 2
    s.delete_vehicle(v)
    assert s.list_routes("group", "", v) == []


def test_geocoder_place_name_uses_zippopotam_then_caches(tmp_path, monkeypatch):
    import io, json as _json
    from ltl import geo
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(url, timeout=0):
        calls.append(url)
        return Resp(_json.dumps({"places": [{"place name": "Berlin", "latitude": "52.5", "longitude": "13.4"}]}).encode())

    monkeypatch.setattr(geo.urllib.request, "urlopen", fake_urlopen)
    g = geo.Geocoder(online=True, cache_path=tmp_path / "gc.json")
    assert g.place_name("DE", "10115") == "Berlin" and len(calls) == 1
    assert g.place_name("DE", "10115") == "Berlin" and len(calls) == 1            # drugi raz z cache
    g.save()
    assert geo.Geocoder(online=False, cache_path=tmp_path / "gc.json").place_name("DE", "10115") == "Berlin"
    assert geo.Geocoder(online=False, cache_path=None).place_name("FR", "75001") == ""   # offline bez cache: puste


def test_extra_pay_counts_only_for_cancelled_orders():
    import copy
    from ltl import route_sheet as rs, workspace as w
    plan = _sheet_plan()
    plan["orders"][0]["extra_pay_eur"] = 300.0
    assert w.order_revenue(plan["orders"][0]) == 1500.0                         # nieanulowane: fracht, dodatkowe ignorowane
    ev = {"total": 1100.0, "profit": 0.0, "fees": 0.0, "fuel": 0.0, "tolls": 0.0}
    route, orders, _ = rs.build_sheet("TR-1", plan, ev, 1100, 5, None)
    assert route["Łącznie (€)"] == 2500 and route["Dodatkowe wynagrodzenie (€)"] == 0 and orders[0]["Łącznie (€)"] == 1500
    plan["orders"][0]["cancelled"] = True                                        # anulowane: tylko dodatkowe, bez frachtu
    assert w.order_revenue(plan["orders"][0]) == 300.0
    route, orders, _ = rs.build_sheet("TR-1", plan, ev, 1100, 5, None)
    assert route["Frachty (€)"] == 1000 and route["Dodatkowe wynagrodzenie (€)"] == 300 and route["Łącznie (€)"] == 1300
    assert orders[0]["Anulowane"] is True and orders[0]["Łącznie (€)"] == 300
    probe = copy.deepcopy(plan)
    df = rs.sheet_frame(orders)
    df.loc[0, "Anulowane"] = False
    assert rs.apply_sheet_edits(probe, df) and probe["orders"][0]["cancelled"] is False
    for k, o in enumerate(plan["orders"]):
        o.update(start_lat=51.5, start_lon=-0.1, end_lat=52.0 + k, end_lon=5.0 + k)
    v = w.to_variant(plan, None, __import__("ltl.costs", fromlist=["CostParams"]).CostParams())
    assert v.revenue == 1300                                                       # wariant (koszty, zysk) liczy ten sam przychód


# ---------------------------------------------------------------- Symulator (jedyna strona Streamlita)
def test_calculator_page_loads_and_saves_pool_for_workspace(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from ltl.storage import Store
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    at.run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["📥 1 · Dane", "📝 2 · Zlecenia", "🏁 3 · Start i punkty", "🏆 4 · Warianty i trasa", "🚚 5 · Warianty FTL"]
    at.checkbox(key="opt_online").uncheck()
    next(b for b in at.button if "przykład" in (b.label or "")).click()
    at.run()
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    pool, _ = Store().get_pool("Domyślny")                                   # zlecenia z wyszukiwania dla Kalkulatora (React) w bazie
    assert len(pool) >= 2 and {"id", "start_postal", "price_eur"} <= set(pool[0])
    assert not any("Kalkulator" == t.label for t in at.tabs)                  # Kalkulator nie jest już częścią Streamlita


def test_valhalla_retries_with_wider_snapping_when_start_cannot_be_routed(monkeypatch):
    """Start na drodze zamkniętej dla ciężarówek / w odciętym kawałku sieci: serwer odpowiada błędem, ale z szerszym promieniem
    szukania drogi trasa się wyznacza (zamiast linii prostej)."""
    from ltl import routing as R
    calls = []

    def fake_post(url, payload, headers=None, timeout=25.0):
        calls.append(payload)
        if not payload["locations"][0].get("radius"):
            raise R.RoutingHTTPError('HTTP 400: {"error_code":442,"error":"No path could be found for input"}')
        shape = R.encode_polyline([(51.7, 18.0), (52.5, 13.4)], 6) if hasattr(R, "encode_polyline") else None
        return {"trip": {"legs": [{"shape": shape, "summary": {"length": 420.0, "time": 18000.0}, "maneuvers": []}]}}

    if not hasattr(R, "encode_polyline"):
        def enc(points, precision=6):
            out, plat, plon = "", 0, 0
            for lat, lon in points:
                for v, p in ((round(lat * 10 ** precision), plat), (round(lon * 10 ** precision), plon)):
                    d = v - p
                    d = ~(d << 1) if d < 0 else d << 1
                    while d >= 0x20:
                        out += chr((0x20 | (d & 0x1F)) + 63)
                        d >>= 5
                    out += chr(d + 63)
                plat, plon = round(lat * 10 ** precision), round(lon * 10 ** precision)
            return out
        R.encode_polyline = enc
    monkeypatch.setattr(R, "_post", fake_post)
    R._LEG_CACHE._d.clear()
    pts = [{"lat": 51.7, "lon": 18.0, "type": "break"}, {"lat": 52.5, "lon": 13.4, "type": "break"}]
    res = R.route_valhalla(pts, R.TruckProfile(), "http://x.test")
    assert res.straight_legs == [] and res.is_real and abs(res.km - 420.0) < 1e-6
    assert len(calls) == 2 and calls[1]["locations"][0]["radius"] == R.SNAP_RADIUS_M
    # gdy i szersze szukanie nie pomaga - linia prosta z opisem błędu
    monkeypatch.setattr(R, "_post", lambda *a, **k: (_ for _ in ()).throw(R.RoutingHTTPError("HTTP 400: nope")))
    R._LEG_CACHE._d.clear()
    res = R.route_valhalla(pts, R.TruckProfile(), "http://y.test")
    assert res.straight_legs == [0] and "nope" in res.error


def test_route_cache_does_not_keep_partially_failed_routes_and_post_retries(monkeypatch):
    """Trasa z odcinkiem liczonym linią prostą (serwer zawiódł) nie może zostać w pamięci na stałe - po powrocie serwera ma się
    wyliczyć od nowa; chwilowe błędy serwera (503) są ponawiane."""
    import time as _t
    from ltl import routing as R
    from ltl import ws_eval
    from ltl.optimizer import Stop, Variant
    leg = lambda: R.Leg(shape=[(0, 0), (1, 1)], km=10, hours=1)
    results = [R.RouteResult(legs=[leg(), leg()], provider="x", is_real=False, straight_legs=[1]),
               R.RouteResult(legs=[leg(), leg()], provider="x", is_real=True, straight_legs=[])]
    calls = []
    monkeypatch.setattr(ws_eval, "route_for_variant", lambda *a, **k: calls.append(1) or results[len(calls) - 1])
    cache = R.LRUCache(10)
    rcfg = type("C", (), {"provider": "valhalla", "truck": R.TruckProfile(), "valhalla_url": "u", "ors_key": "", "speed_kmh": 65.0,
                          "opts": R.RouteOptions()})()
    get = ws_eval.make_route_fn(rcfg, cache)
    v = Variant(order_ids=[], stops=[Stop("S", "S", "PL", "1", "", 50.0, 19.0), Stop("A", "L", "DE", "2", "", 52.0, 10.0)],
                revenue=0, cost={}, profit=0, total_km=0, loaded_km=0, empty_km=0, detour_km=0, days=0, drive_h=0, peak_ldm=0, peak_weight_t=0)
    assert get(v, []).straight_legs == [1] and get(v, []).straight_legs == [1] and len(calls) == 1      # krótko pamięta
    real_time = _t.time
    monkeypatch.setattr(ws_eval.time, "time", lambda: real_time() + 60)
    assert get(v, []).straight_legs == [] and len(calls) == 2                                            # po chwili liczy od nowa

    import io, urllib.error
    seen = []

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_open(req, timeout=0):
        seen.append(1)
        if len(seen) < 3:
            raise urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO(b"busy"))
        return Resp(b'{"ok": true}')
    monkeypatch.setattr(R.urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    assert R._post("http://x", {}) == {"ok": True} and len(seen) == 3


def test_valhalla_442_ladder_snaps_to_main_roads_then_drops_truck_limits(monkeypatch):
    """HTTP 442 „No path could be found" (start na wiejskiej drodze z limitem dla ciężarówek): kolejne próby przyciągają punkty do dróg
    głównych, a na końcu pomijają ograniczenia pojazdu - z uwagą dla użytkownika, co uproszczono."""
    from ltl import routing as R
    err = R.RoutingHTTPError('HTTP 400: {"error_code":442,"error":"No path could be found for input"}')
    shape = R.encode_polyline([(50.8, 19.1), (52.4, 10.8)], 6)
    ok = {"trip": {"legs": [{"shape": shape, "summary": {"length": 700.0, "time": 28000.0}, "maneuvers": []}]}}
    pts = [{"lat": 50.8, "lon": 19.1, "type": "break"}, {"lat": 52.4, "lon": 10.8, "type": "break"}]

    def run(accept):
        calls = []

        def fake(url, payload, headers=None, timeout=25.0):
            calls.append(payload)
            if accept(payload):
                return ok
            raise err
        monkeypatch.setattr(R, "_post", fake)
        R._LEG_CACHE.clear()
        return R.route_valhalla(pts, R.TruckProfile(), "http://t.test"), calls

    res, calls = run(lambda p: p["locations"][0].get("search_filter") is not None)
    assert res.straight_legs == [] and len(calls) == 3 and "dróg głównych" in res.notes[0] and "bez ograniczeń" not in res.notes[0]
    res, calls = run(lambda p: "weight" not in p["costing_options"]["truck"])
    assert res.straight_legs == [] and len(calls) == 4 and "bez ograniczeń wymiarów" in res.notes[0]
    res, calls = run(lambda p: False)
    assert res.straight_legs == [0] and "442" in res.error and not res.notes


def test_ghost_routes_are_grey_labeled_and_light():
    """Nieaktywne warianty rankingu: jedna uproszczona linia na wariant (wszystkie odcinki), podpis = numer z tabeli, limit liczby."""
    from ltl.mapview import ghost_routes
    from ltl.routing import Leg, RouteResult
    import numpy as np
    shape = [(50 + i * 0.001, 19 + i * 0.002) for i in range(2000)]
    r = RouteResult(legs=[Leg(shape=shape, km=1, hours=1), Leg(shape=shape[::-1], km=1, hours=1)])
    out = ghost_routes([("#2", "T1 + T2", r), ("#3", "T3", RouteResult()), ("#4", "T4", r)])
    assert [g["label"] for g in out] == ["#2", "#4"]                       # pusta trasa pominięta
    assert out[0]["title"] == "T1 + T2" and 2 <= len(out[0]["shape"]) < 400  # uproszczona, nie 4000 punktów
    assert len(ghost_routes([(f"#{i}", "", r) for i in range(100)], limit=40)) == 40


def test_calculator_removing_variants_and_orders_recomputes_ranking(tmp_path, monkeypatch):
    """Usuwanie z wyszukiwania: wariant (zestaw zleceń) ginie z rankingu, usunięte zlecenie znika ze wszystkich wariantów
    i z puli dla Kalkulatora; „Przywróć wszystko" wraca do pełnej listy."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from ltl.storage import Store
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    at.run()
    at.checkbox(key="opt_online").uncheck()
    next(b for b in at.button if "przykład" in (b.label or "")).click()
    at.run()
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    sets = lambda: ["+".join(sorted(r.variant.order_ids)) for r in at.session_state["ranked"]["ranked"]]
    start = sets()
    assert len(start) >= 3
    # 1) usuń tylko pierwszy wariant: znika z rankingu, jego zlecenia zostają
    next(b for b in at.button if (b.label or "").startswith("🗑️ Usuń tylko ten wariant")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["removed"]["variants"] == [start[0]] and start[0] not in sets() and not at.session_state["removed"]["orders"]
    assert len(sets()) >= len(start) - 1
    # 2) usuń zlecenie z kolejnego pierwszego wariantu: nie ma go w żadnym wariancie ani w puli dla Kalkulatora
    victim = at.session_state["ranked"]["ranked"][0].variant.order_ids[0]
    at.multiselect[next(i for i, m in enumerate(at.multiselect) if (m.label or "") == "Zlecenia do usunięcia")].select(victim)
    at.run()
    next(b for b in at.button if (b.label or "").startswith("🗑️ Usuń zaznaczone zlecenia")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["removed"]["orders"] == [victim]
    assert all(victim not in s.split("+") for s in sets())
    assert victim not in {o["id"] for o in Store().get_pool("Domyślny")[0]}
    # 3) przywróć wszystko
    next(b for b in at.button if "Przywróć wszystko" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["removed"] == {"aid": at.session_state["removed"]["aid"], "orders": [], "variants": []}
    assert sets() == start


def test_streamlit_ranking_preview_without_estimates_is_a_view_only(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    at.run()
    at.checkbox(key="opt_online").uncheck()
    next(b for b in at.button if "przykład" in (b.label or "")).click()
    at.run()
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    checked = [r.variant.order_ids for r in at.session_state["ranked"]["ranked"]]                   # wszystkie sprawdzone na drogach (tabela pokazuje pierwsze s_topn)
    assert len(checked) >= 3
    radio = at.radio(key="vt_view_ltl")
    assert radio.value == "Zysk z szacunkami" and radio.options == ["Zysk z szacunkami", "Zysk bez szacunków", "Tylko ceny z ofert"]
    for view in ("Zysk bez szacunków", "Tylko ceny z ofert", "Zysk z szacunkami"):
        at.radio(key="vt_view_ltl").set_value(view)
        at.run()
        assert not at.exception, (view, [e.value for e in at.exception])
        assert [r.variant.order_ids for r in at.session_state["ranked"]["ranked"]] == checked      # podgląd niczego nie przelicza
        assert any("Podgląd:" in (c.value or "") for c in at.caption) == (view != "Zysk z szacunkami")


def test_old_streamlit_workspaces_are_pruned_but_react_ones_and_fresh_ones_stay(tmp_path):
    from ltl.storage import Store
    st_ = Store(tmp_path / "w.db")
    st_.save_sim_workspace("st:old", {"saved_at": "2020-01-01T00:00:00"})
    st_.save_sim_workspace("st:new", {"saved_at": "2099-01-01T00:00:00"})
    st_.save_sim_workspace("Domyślny", {"saved_at": "2020-01-01T00:00:00"})                  # stan Symulatora w React (inny klucz) zostaje
    assert st_.prune_sim_workspaces("st:") == 1
    assert st_.get_sim_workspace("st:old") is None and st_.get_sim_workspace("st:new") and st_.get_sim_workspace("Domyślny")


def _streamlit_with_example(tmp_path, monkeypatch, token="abc123def456", before=None):
    """Symulator w Streamlicie z wczytanym przykładem i wyszukanymi wariantami (adres ze znacznikiem stanu roboczym ``?w=``)."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    if token:
        at.query_params["w"] = token
    if before:
        before(at)
    at.run()
    at.checkbox(key="opt_online").uncheck()
    next(b for b in at.button if "przykład" in (b.label or "")).click()
    at.run()
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _variant_sets(at, key="ranked"):
    return [sorted(r.variant.order_ids) for r in at.session_state[key]["ranked"]]


def test_streamlit_state_survives_page_refresh_and_a_new_tab_starts_clean(tmp_path, monkeypatch):
    """F5 w Symulatorze (Streamlit) zaczyna nową sesję, ale adres ma znacznik stanu roboczego (?w=): zlecenia z poprawkami, usunięcia, przypięcia i ręczne warianty wracają."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    at = _streamlit_with_example(tmp_path, monkeypatch)
    tok = at.query_params["w"]
    assert len(tok) >= 6 and at.session_state["ws_sig"]                                         # stan zapisany w bazie
    n_orders = len(at.session_state["current_orders"])
    at.session_state["fixed_pending"] = {"T3"}
    at.run()
    next(b for b in at.button if "Ponów obliczenia" in (b.label or "")).click()
    at.run()
    victim = at.session_state["ranked"]["ranked"][0].variant.order_ids[-1]
    at.multiselect[next(i for i, m in enumerate(at.multiselect) if (m.label or "") == "Zlecenia do usunięcia")].select(victim)
    at.run()
    next(b for b in at.button if (b.label or "").startswith("🗑️ Usuń zaznaczone zlecenia")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    before = _variant_sets(at)
    # odświeżenie strony: nowa sesja z tym samym znacznikiem
    f5 = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    f5.query_params["w"] = tok
    f5.run()
    assert not f5.exception, [e.value for e in f5.exception]
    assert len(f5.session_state["current_orders"]) == n_orders and f5.session_state["analysis"]["id"] == 1
    assert f5.session_state["removed"]["orders"] == [victim] and f5.session_state["fixed_applied"] == frozenset({"T3"}) and f5.session_state["fixed_pending"] == {"T3"}
    assert any("Przywrócono dane po odświeżeniu strony" in (x.value or "") for x in f5.success)
    assert _variant_sets(f5) == before                                                           # te same warianty (tabela, usunięcia i przypięcie)
    # nowa karta bez znacznika: czysty widok (stan nie miesza się między osobami)
    fresh = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    fresh.run()
    assert not fresh.exception and not fresh.session_state["analysis"] if "analysis" in fresh.session_state else True
    assert fresh.query_params["w"] != tok
    # „Wyczyść” kasuje też zapis (po F5 nie wraca)
    next(b for b in at.button if "Wyczyść" in (b.label or "")).click()
    at.run()
    gone = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    gone.query_params["w"] = tok
    gone.run()
    assert not gone.exception and not ("analysis" in gone.session_state and gone.session_state["analysis"])


def test_streamlit_pinned_orders_become_mandatory_after_recompute_and_variants_can_be_edited(tmp_path, monkeypatch):
    at = _streamlit_with_example(tmp_path, monkeypatch, token="pins12345678")
    assert _variant_sets(at) == [["T5", "T7"], ["T4", "T7"], ["T3", "T7"]] and at.session_state["fixed_applied"] == frozenset()
    # przypięcie jeszcze niczego nie zmienia: ranking czeka na „Ponów obliczenia” (jest ostrzeżenie)
    at.session_state["fixed_pending"] = {"T3"}
    at.run()
    assert _variant_sets(at) == [["T5", "T7"], ["T4", "T7"], ["T3", "T7"]] and any("Zmieniono zafixowane zlecenia" in w.value for w in at.warning)
    next(b for b in at.button if "Ponów obliczenia" in (b.label or "")).click()
    at.run()
    assert not at.exception and at.session_state["fixed_applied"] == frozenset({"T3"})
    assert _variant_sets(at) and all("T3" in s for s in _variant_sets(at))                      # obowiązkowe w każdym wariancie
    assert not any("Zmieniono zafixowane zlecenia" in w.value for w in at.warning)
    at.session_state["fixed_pending"] = set()                                                  # odznaczenie i ponowienie obliczeń zwalnia zlecenie
    at.session_state["vo_base"] = None                                                         # (tabela edytora jest odbudowywana ze stanu przypięć)
    at.run()
    next(b for b in at.button if "Ponów obliczenia" in (b.label or "")).click()
    at.run()
    assert at.session_state["fixed_applied"] == frozenset() and _variant_sets(at) == [["T5", "T7"], ["T4", "T7"], ["T3", "T7"]]
    # edycja składu wariantu: zestaw, który się nie mieści, daje komunikat; mieszczący się zmienia wariant w miejscu (bez przestawiania rankingu)
    pick = lambda oid: next(m for m in at.multiselect if (m.label or "").startswith("➕ Dodaj")).set_value([oid])
    apply_ = lambda: next(b for b in at.button if (b.label or "").startswith("💾 Zapisz zmiany w wariancie")).click()
    pick("T1")
    at.run()
    apply_()
    at.run()
    assert any("Nie da się ułożyć trasy dla zestawu T5 + T7 + T1" in e.value for e in at.error) and not at.session_state["manual_variants"]
    pick("T4")
    at.run()
    apply_()
    at.run()
    assert not at.exception and at.session_state["manual_variants"] == [{"kind": "ltl", "ids": ["T4", "T5", "T7"]}]
    assert _variant_sets(at) == [["T4", "T5", "T7"], ["T4", "T7"], ["T3", "T7"]]               # pierwszy wariant zmieniony w miejscu
    assert any((d.value["Zlecenia"].astype(str).str.startswith("✏️")).any() for d in at.dataframe if "Zlecenia" in d.value.columns)
    # „Ponów obliczenia”: ranking liczony od nowa, a ręczny wariant zostaje w nim (✏️) na swoim miejscu
    next(b for b in at.button if "Ponów obliczenia" in (b.label or "")).click()
    at.run()
    assert not at.exception and ["T4", "T5", "T7"] in _variant_sets(at) and ["T5", "T7"] in _variant_sets(at)
    # usunięcie wariantu usuwa też jego ręczną wersję
    next(b for b in at.button if (b.label or "").startswith("🗑️ Usuń tylko ten wariant")).click()
    at.run()
    assert not at.exception


def test_streamlit_owned_orders_are_mandatory_in_every_variant(tmp_path, monkeypatch):
    import pandas as pd
    from ltl.ownpoints import OWNED_ORDER_COLS, editor_frame
    base = editor_frame(OWNED_ORDER_COLS, [{"Zleceniodawca": "Nasz klient", "Kraj zał.": "FR", "Kod zał.": "77140", "Miejscowość zał.": "Nemours", "Kraj rozł.": "GB",
                                       "Kod rozł.": "G1 1", "Miejscowość rozł.": "Glasgow", "LDM": 3.0, "Waga (t)": 4.0, "Cena (EUR)": 500.0}])
    at = _streamlit_with_example(tmp_path, monkeypatch, token="owned1234567", before=lambda a: a.session_state.__setitem__("owned_base", base))
    sets = _variant_sets(at)
    assert sets and all("O1" in s for s in sets)                                               # posiadane zlecenie jedzie w każdym wariancie
    assert any("posiadane" in (c.value or "") and "O1" in (c.value or "") for c in at.caption)
    assert at.session_state["owned_out"].iloc[0]["Zleceniodawca"] == "Nasz klient"


def test_in_switzerland_bbox_prefilter_gives_same_result_as_full_ray_casting():
    import numpy as np
    from ltl import regions as R
    rng = np.random.default_rng(3)
    lat, lon = rng.uniform(44, 49, 20000), rng.uniform(4, 13, 20000)
    assert (R.in_switzerland(lat, lon) == R._ray_cast(lat, lon)).all()
    assert R.in_switzerland([46.8, 52.5], [8.2, 13.4]).tolist() == [True, False]            # Szwajcaria / Berlin
    assert R.in_switzerland([], []).shape == (0,) and not R.shape_in_switzerland([])


def test_price_rule_exceptions_parsing_and_editing():
    from ltl.pricing import PriceRule, parse_pairs
    assert parse_pairs("GB>FR, ch>fr;DE > PL, bad, X>Y, GB>FRA") == [("GB", "FR"), ("CH", "FR"), ("DE", "PL")]
    df = pd.DataFrame([("GB", "FR", 5.0, None), ("CH", "FR", 5.0, None), ("FR", "GB", 5.0, None), ("IT", "FR", 5.0, None),
                       ("DE", "FR", 5.0, None)], columns=["start_country", "end_country", "ldm", "price_eur"])
    out = apply_price_rules(df, DEFAULT_RULES)
    # GB->FR i CH->FR: 5 x 150 = 750 (reguły z GB / z CH); FR->GB: do Anglii 300; IT->FR i DE->FR: Europa 200
    assert out.price_used_eur.tolist() == [750, 750, 1500, 1000, 1000]
    # z GB i CH do całej Europy (także BE/NL/LU/DE i między sobą) stawka 150; w drugą stronę (do GB/CH z innych krajów) wyższe stawki
    d2 = pd.DataFrame([(o, d, 5.0, None) for o in ("GB", "CH") for d in ("IT", "AT", "CZ", "SK", "DE", "NL")] +
                      [("IT", "GB", 5.0, None), ("AT", "CH", 5.0, None), ("GB", "CH", 5.0, None), ("CH", "GB", 5.0, None)],
                      columns=["start_country", "end_country", "ldm", "price_eur"])
    assert apply_price_rules(d2, DEFAULT_RULES).price_used_eur.tolist() == [750] * 12 + [1500, 1250, 750, 750]
    assert parse_pairs("GB>*, *>FR, *>*, GB>") == [("GB", "*"), ("*", "FR")]
    frame = rules_to_frame(DEFAULT_RULES)
    frame.loc[frame["Reguła"] == "Europa", "Wyjątki (zał.>rozł.)"] = ""                    # użytkownik kasuje wyjątki w edytorze
    assert apply_price_rules(df, frame_to_rules(frame)).price_used_eur.tolist()[:2] == [1000, 1000]
    assert frame_to_rules(rules_to_frame(DEFAULT_RULES)) == DEFAULT_RULES                  # kolejny zapis/odczyt bez zmian
    old = frame.drop(columns=["Wyjątki (zał.>rozł.)"])                                     # stary format zapisany bez kolumny wyjątków
    assert frame_to_rules(old)[-1] == PriceRule("Europa", "both", "BE,NL,LU,DE,IT,AT,CZ,SK,FR", 200.0, 500.0)


def test_ftl_is_type_or_more_than_11_9_ldm_and_has_no_estimated_price():
    from ltl.eligibility import FTL_MIN_LDM, FleetProfile, check_eligibility, is_ftl
    from ltl.pipeline import classify_orders
    from ltl.duplicates import DupParams
    assert FTL_MIN_LDM == 11.9
    df = pd.DataFrame({"start_country": ["DE"] * 6, "end_country": ["PL"] * 6, "start_postal": list("123456"), "end_postal": list("abcdef"),
                       "ldm": [11.9, 11.91, 13.6, 5.0, 5.0, None], "price_eur": [None, None, None, None, 900.0, None],
                       "load_type": ["", "", "LTL", "FTL", "ftl", ""], "weight_t": [5.0] * 6})
    assert is_ftl(df).tolist() == [False, True, True, True, True, False]                    # 11,9 jeszcze nie FTL; „FTL" z oferty też; typ „LTL" nie chroni
    why = check_eligibility(df, FleetProfile(allow_ftl=False))
    assert why.tolist() == ["", "FTL", "FTL", "FTL", "FTL", ""]                              # wyłączone FTL naprawdę je wyłącza
    assert (check_eligibility(df, FleetProfile(allow_ftl=True)) == "").all()
    priced = apply_price_rules(df, DEFAULT_RULES)
    assert priced.price_kind.tolist() == ["szacunek", "brak", "brak", "brak", "oferta", "brak"]   # FTL bez ceny: brak szacunku; z ceną - oferta
    assert priced.price_note.iloc[1] == "FTL: bez ceny szacunkowej" and priced.price_used_eur.iloc[4] == 900.0
    out = classify_orders(df, DEFAULT_RULES, True, FleetProfile(allow_ftl=True, exclude_cabotage=False), DupParams(enabled=False))
    assert out.load_type.tolist() == ["", "FTL", "FTL", "FTL", "FTL", ""]                    # typ uzupełniony dla >11,9 LDM
    assert "FTL" in out.exclusion.iloc[1] and out.exclusion.iloc[4] == ""                     # FTL z ceną wchodzi do wyszukiwania
    off = classify_orders(df, DEFAULT_RULES, True, FleetProfile(allow_ftl=False, exclude_cabotage=False), DupParams(enabled=False))
    assert [("FTL" in e) for e in off.exclusion] == [False, True, True, True, True, False]


def test_calculator_ftl_has_own_ranking_and_switch_really_disables_it(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=180)
    at.run()
    at.checkbox(key="opt_online").uncheck()
    next(b for b in at.button if "przykład" in (b.label or "")).click()
    at.run()
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    sets = lambda k: sorted("+".join(sorted(r.variant.order_ids)) for r in at.session_state[k]["ranked"])
    assert "🚚 5 · Warianty FTL" in [t.label for t in at.tabs]
    assert sets("ranked_ftl") == ["T1", "T2", "T6"]                      # trzy zlecenia 13,6 LDM z przykładu: osobny ranking FTL
    ltl = sets("ranked")
    assert ltl and not any(i in ("T1", "T2", "T6") for s in ltl for i in s.split("+"))     # w rankingu LTL nie ma zleceń FTL
    # wyłączenie FTL: oferty FTL są wykluczone z wyszukiwania, zakładka FTL pokazuje komunikat, LTL bez zmian
    at.checkbox(key="s_ftl").uncheck()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Wyszukiwanie FTL jest wyłączone" in i.value for i in at.info)
    assert sets("ranked") == ltl
    from ltl.storage import Store
    pool_ids = {o["id"] for o in Store().get_pool("Domyślny")[0]}
    assert not ({"T1", "T2", "T6"} & pool_ids)                           # nie trafiają też do puli dla Kalkulatora


def test_optimizer_single_order_variants_only_when_allowed():
    from ltl.optimizer import OptimizerParams, find_best_combinations
    df = _orders([("F", 52.5, 13.4, 48.8, 2.3, 13.6, 20.0, 2500), ("S1", 52.4, 13.5, 48.9, 2.4, 1.0, 1.0, 300)])
    df["load_date"] = [pd.Timestamp("2026-10-30").date()] * 2
    cost = CostParams()
    plain, _ = find_best_combinations(df, cost, OptimizerParams(max_detour_km=500))
    assert all(len(v.order_ids) >= 2 for v in plain)
    single, _ = find_best_combinations(df, cost, OptimizerParams(max_detour_km=500, allow_single=True))
    assert {tuple(v.order_ids) for v in single} >= {("F",)}              # samo FTL jest wariantem


def _dup_row(i, sp, ep, sc="DE", ec="PL", scity="", ecity="", d="2026-12-07", lf=None, lt=None):
    return dict(id=i, start_country=sc, start_postal=sp, start_city=scity, end_country=ec, end_postal=ep, end_city=ecity,
                load_date=d, load_from=lf, load_to=lt, weight_t=5.0, ldm=3.0)


def test_city_key_dates_as_windows_and_chain_closure_in_duplicates():
    import pandas as pd
    from ltl.duplicates import DupParams, city_key, dates_ok, find_duplicates
    assert city_key("Évreux") == city_key("EVREUX") == "evreux" and city_key("Leeds (Garforth)") == "leeds"
    assert city_key("Praga - Wola") == "praga" and city_key("Ab") == "" and city_key(None) == "" and city_key(float("nan")) == ""
    # ta sama miejscowość = to samo miejsce, mimo różnych kodów w innych rejonach
    df = pd.DataFrame([_dup_row("A", "20095", "00-001", scity="Hamburg", ecity="Warszawa"),
                       _dup_row("B", "22113", "01-777", scity="HAMBURG", ecity="Warszawa"),        # inne kody (inne początki), te same miejscowości
                       _dup_row("C", "23552", "01-777", scity="Lübeck", ecity="Warszawa")])         # inne miasto odbioru
    prio = pd.Series([2.0, 1.0, 1.0], index=df.index)
    assert find_duplicates(df, prio, DupParams(chain=False, city_match=False, date_windows=False)) == {}
    assert find_duplicates(df, prio, DupParams()) == {1: "A"}
    # daty jako okna: zachodzące na siebie okna zgodne, rozłączne się wykluczają, brak daty = zgodne
    win = lambda a, b: dict(load_date=a, load_from=pd.Timestamp(a), load_to=pd.Timestamp(b) + pd.Timedelta(hours=23))
    assert dates_ok(win("2026-12-07", "2026-12-09"), dict(load_date="2026-12-08"), DupParams())
    assert not dates_ok(win("2026-12-07", "2026-12-09"), dict(load_date="2026-12-08"), DupParams(date_windows=False))      # dawniej: różne dni
    assert not dates_ok(win("2026-12-07", "2026-12-08"), dict(load_date="2026-12-12"), DupParams())
    assert dates_ok(dict(load_date=None), dict(load_date="2026-12-12"), DupParams())
    # przechodniość: A~B, B~C, ale A!~C; priorytety A > C > B. Dawna wersja zostawia C, nowa łączy całą grupę w A
    ch = pd.DataFrame([_dup_row("A", "20095", "00-001"), _dup_row("B", "20095", "00-002"), _dup_row("C", "20099", "00-002")])
    p2 = pd.Series([3.0, 1.0, 2.0], index=ch.index)
    assert find_duplicates(ch, p2, DupParams(chain=False, city_match=False)) == {1: "A"}
    assert find_duplicates(ch, p2, DupParams()) == {1: "A", 2: "A"}


def test_geo_chain_is_capped_and_variant_guard_blocks_near_identical_orders():
    import pandas as pd
    from ltl.duplicates import DupParams, find_geo_duplicates
    from ltl.optimizer import OptimizerParams, find_best_combinations

    def row(i, slat, elat, d="2026-12-01"):
        return {"id": i, "start_country": "FR", "start_postal": "x", "end_country": "GB", "end_postal": "y", "start_lat": slat, "start_lon": 2.0,
                "end_lat": elat, "end_lon": -1.0, "weight_t": 5.0, "ldm": 3.0, "load_date": d, "start_geo": "online", "end_geo": "online"}
    # łańcuch sąsiadów co 8 km (A..F: 0, 8, ..., 40 km od A); promień 10 km, więc limit dryfu od wzorca = 30 km
    km = 8 / 111.2
    chain = pd.DataFrame([row(c, 48.0 + k * km, 52.0 + k * km) for k, c in enumerate("ABCDEF")])
    prio = pd.Series([6, 5, 4, 3, 2, 1.0], index=chain.index)
    ids = chain["id"].tolist()
    named = lambda d: {ids[i]: v for i, v in d.items()}
    # bez łączenia przechodniego: każdy jest duplikatem tylko zachowanego sąsiada (A zostaje, B jego duplikatem, C - B już nie zachowane...)
    assert named(find_geo_duplicates(chain, prio, DupParams(geo_radius_km=10.0, chain=False))) == {"B": "A", "D": "C", "F": "E"}
    # grupa przechodnia: A wchłania B, C, D (do 30 km); E (32 km) i F zostają osobną grupą z wzorcem E
    assert named(find_geo_duplicates(chain, prio, DupParams(geo_radius_km=10.0))) == {"B": "A", "C": "A", "D": "A", "F": "E"}
    # zapora w wariancie: dwa zlecenia o końcach w 35 km i zgodnych datach nie jadą razem; rozłączne daty albo większa odległość - jadą
    base = dict(start_country="FR", end_country="GB", start_postal="1", end_postal="2", weight_t=3.0, price_eur=900.0,
                unload_date=None, client="", load_from=None, load_to=None, start_city="", end_city="")

    def orders(d2, off_km):
        a = dict(base, id="A", start_lat=48.0, start_lon=2.0, end_lat=52.0, end_lon=-1.0, ldm=3.0, load_date=pd.Timestamp("2026-12-01").date())
        b = dict(base, id="B", start_lat=48.0 + off_km / 111.2, start_lon=2.0, end_lat=52.0 + off_km / 111.2, end_lon=-1.0, ldm=4.0,
                 load_date=pd.Timestamp(d2).date())
        return pd.DataFrame([a, b])
    cost = CostParams()
    together = lambda df, prm: any(set(v.order_ids) == {"A", "B"} for v in find_best_combinations(df, cost, prm)[0])
    free, guard = OptimizerParams(max_detour_km=500, max_load_date_gap_days=None), OptimizerParams(max_detour_km=500, max_load_date_gap_days=None, dup_radius_km=35.0)
    assert together(orders("2026-12-01", 20), free)                    # bez zapory łączą się
    assert not together(orders("2026-12-01", 20), guard)               # 20 km < 35 km, ta sama data: to samo zlecenie
    assert together(orders("2026-12-01", 60), guard)                   # 60 km > 35 km: osobne ładunki
    assert together(orders("2026-12-09", 20), guard)                   # rozłączne daty: osobne ładunki


def test_twin_offers_never_share_a_variant_whatever_their_dates():
    """Ta sama trasa (końce w promieniu zapory), identyczna waga, LDM i cena = bliźniaki (jedna oferta wystawiona na dwa dni): nie jadą razem, nawet gdy daty są rozłączne."""
    base = dict(start_country="FR", end_country="GB", start_postal="1", end_postal="2", weight_t=3.0, price_eur=900.0, ldm=3.0,
                unload_date=None, client="", load_from=None, load_to=None, start_city="", end_city="")

    def pair(day_b, price_b=900.0, ldm_b=3.0, off_km=10):
        a = dict(base, id="A", start_lat=48.0, start_lon=2.0, end_lat=52.0, end_lon=-1.0, load_date=pd.Timestamp("2026-12-15").date())
        b = dict(base, id="B", start_lat=48.0 + off_km / 111.2, start_lon=2.0, end_lat=52.0 + off_km / 111.2, end_lon=-1.0, price_eur=price_b, ldm=ldm_b,
                 load_date=pd.Timestamp(day_b).date())
        return pd.DataFrame([a, b])
    together = lambda df, prm: any(set(v.order_ids) == {"A", "B"} for v in find_best_combinations(df, CostParams(), prm)[0])
    free = OptimizerParams(max_detour_km=500, max_load_date_gap_days=None)
    guard = OptimizerParams(max_detour_km=500, max_load_date_gap_days=None, dup_radius_km=50.0)
    assert together(pair("2026-12-16"), free)                              # bez zapory (0 km = wyłączona) mogłyby jechać razem
    assert not together(pair("2026-12-16"), guard)                         # dwa kolejne dni, ten sam ładunek: bliźniaki
    assert not together(pair("2026-12-30"), guard)                         # także przy rozłącznych datach
    assert together(pair("2026-12-16", price_b=1100.0), guard)             # inna cena: osobny ładunek
    assert together(pair("2026-12-16", ldm_b=4.0), guard)                  # inny LDM: osobny ładunek
    assert together(pair("2026-12-16", off_km=80), guard)                  # trasa dalej niż promień zapory: osobny ładunek


def test_candidate_limit_is_large_enough_to_keep_a_cheap_companion_order():
    """Domyślny limit kandydatów (1000) nie odrzuca zlecenia o niskiej cenie za km, które jest świetnym dodatkiem do drogiej trasy."""
    assert OptimizerParams().candidate_limit == 1000
    rows = [("MAIN", 52.5, 13.4, 48.9, 2.35, 6.0, 12, 2000)]
    rows += [(f"X{i}", 40.0, -3.0, 38.0, -9.0, 6.0, 12, 5000) for i in range(400)]                     # 400 identycznych ofert o wyższej cenie za km, daleko od trasy (nie łączą się ze sobą)
    rows += [("TINY", 52.52, 13.5, 48.8, 2.40, 0.5, 0.5, 60)]                                         # mały ładunek tuż obok trasy głównej: niska cena za km
    v, st = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=100, top_n=5000))
    assert st["candidates"] == len(rows) and any({"MAIN", "TINY"} <= set(x.order_ids) for x in v)
    old, _ = find_best_combinations(_orders(rows), CostParams(), OptimizerParams(max_detour_km=100, top_n=5000, candidate_limit=300))
    assert not any("TINY" in x.order_ids for x in old)                     # dawny limit 300 pomijał takie zlecenie


def test_dup_report_script_runs_on_history_export(tmp_path, capsys):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parent.parent / "scripts"))
    import dup_report
    head = "id;source;client;start_country;start_postal;start_city;end_country;end_postal;end_city;load_date;unload_date;weight_t;ldm;distance_km;price_eur;load_type\n"
    rows = ["1;Timocom;A;DE;20095;Hamburg;PL;00-001;Warszawa;2026-12-07;2026-12-08;5;3;900;800;LTL",
            "2;Timocom;B;DE;20095;Hamburg;PL;00-001;Warszawa;2026-12-07;2026-12-08;9;6;900;900;LTL",        # te same kody: duplikat
            "3;Trans.eu;;DE;22113;HAMBURG;PL;01-777;Warszawa;2026-12-07;2026-12-08;5;3;900;700;LTL",        # ta sama miejscowość, inne kody
            "4;Trans.eu;;FR;75001;Paris;GB;SW1A 1;London;2026-12-07;2026-12-08;2;2;900;700;LTL"]
    csv = tmp_path / "h.csv"
    csv.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
    assert dup_report.main([str(csv), "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Duplikaty STARE: 1" in out and "NOWE: 2" in out                      # nowe wykrywanie łapie też tę samą miejscowość
    assert (tmp_path / "dup_report_groups.csv").exists() and (tmp_path / "dup_report_survivors.csv").exists()


def test_start_script_survives_crlf_checkout_and_dockerfile_strips_cr(tmp_path):
    """Windows (autocrlf) zamienia LF na CRLF w scripts/start.sh, przez co `sh` w kontenerze kończył się błędem składni przy `then`."""
    import subprocess
    from pathlib import Path as _P
    root = _P(__file__).resolve().parent.parent
    docker = (root / "Dockerfile").read_text()
    assert "sed -i 's/\\r$//' scripts/start.sh" in docker                              # Dockerfile usuwa CR po skopiowaniu plików
    assert "*.sh text eol=lf" in (root / ".gitattributes").read_text()                   # a git nie powinien ich dodawać
    crlf = tmp_path / "start.sh"
    crlf.write_bytes((root / "scripts" / "start.sh").read_text().replace("\n", "\r\n").encode())
    bad = subprocess.run(["sh", "-n", str(crlf)], capture_output=True, text=True)
    assert bad.returncode != 0                                                         # CRLF rzeczywiście psuje skrypt...
    crlf.write_bytes(crlf.read_bytes().replace(b"\r\n", b"\n"))                         # ...a to samo, co robi sed w Dockerfile, go naprawia
    assert subprocess.run(["sh", "-n", str(crlf)], capture_output=True, text=True).returncode == 0


def test_timocom_uklad_pionowy_jedno_pole_na_linie():
    """Kopia z Timocom (każde pole w osobnej linii, oferta kończy się „n/m”, opisem pojazdu i „Nie”)."""
    from pathlib import Path
    from ltl.parsers import parse_orders
    txt = (Path(__file__).parent / "data" / "timocom_pionowy.txt").read_text(encoding="utf-8")
    df = parse_orders(txt)
    assert len(df) == 13
    assert (df["source"] == "Timocom").all()
    a = df.iloc[0]
    assert a.client == '"Omega Logistic" Daniel Kowalski'
    assert (a.start_country, a.start_postal, a.start_city) == ("GB", "LL48 6", "Blaenau Ffestiniog")
    assert (a.end_country, a.end_postal, a.end_city) == ("PL", "33-380", "Krynica-Zdrój")
    assert (a.load_date.month, a.load_date.day) == (12, 3) and (a.unload_date.month, a.unload_date.day) == (12, 4)
    assert (a.weight_t, a.ldm, a.distance_km, a.price_eur) == (29.0, 13.6, 2181.0, 5000.0)
    assert (a.load_to - a.load_from).days == 5          # „03.12 +5” = okno 5 dni
    # puste kody (IE), cena „-”, cena w GBP, opis pojazdu (ADR)
    assert df.iloc[3].end_postal == "1" and df.iloc[3].end_city == "Dublin"
    assert df.iloc[9].end_postal == "" and df.iloc[9].status == "Do negocjacji"
    assert round(df.iloc[6].price_eur) == 580 and "GBP" in df.iloc[6].defaults_used
    assert df.iloc[10].extras == "ADR" and df.iloc[10].client == "DEDICATED LOGISTICS SPECIALISTS LIMITED"
    # żadna oferta nie dostaje danych sąsiedniej (klient „Nie”, rozładunek przed załadunkiem)
    assert "Nie" not in set(df.client)
    assert (df.unload_date >= df.load_date).all()


def test_timocom_uklad_data_przed_miejscem_i_ldm_przed_waga():
    """Kopia z Timocom w układzie „data, miejsce, data, miejsce, km, cena, n/m, LDM, waga, nadwozie”: data stoi PRZED swoim miejscem, a LDM przed wagą.
    Dawny parser brał takie pole za układ ogólny - daty rozładunku lądowały przed załadunkiem, LDM i waga były zamienione, a klientem było „Nie”."""
    from datetime import date
    from pathlib import Path
    from ltl import parsers as P
    txt = (Path(__file__).parent / "data" / "timocom_data_przed_miejscem.txt").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in txt.split("\n") if ln.strip()]
    assert P._is_timocom_vertical(lines)                                                  # „n/m” i 5 linii do „Nie” (dawniej wymagane dokładnie 2)
    raw = P._parse_timocom_vertical(lines, ref=date(2026, 12, 16))
    assert len(raw) == 14 and all(o.row for o in raw)
    a, ycl, grupa, magnus, maplog = raw[0], raw[6], raw[8], raw[12], raw[10]
    assert a.client == "Tovar-Log sp. z o.o." and (a.start, a.end) == (("PL", "00-002", "Warszawa"), ("PL", "81-364", "Gdynia"))      # ocena „4,9” nie wchodzi do nazwy
    assert (a.load_date, a.unload_date) == (date(2026, 12, 8), date(2026, 12, 8)) and (a.load_to - a.load_from).days == 22 and (a.unload_to - a.unload_from).days == 23
    assert (a.ldm, a.weight_t, a.distance_km, a.price_eur, a.negotiable) == (11.25, 27.6, 373.0, None, True)
    assert a.body.startswith("Niskopodwoziówka") and not a.extras
    assert (ycl.price_eur, ycl.extras, ycl.end) == (2200.0, "Lokalizacja GPS", ("CH", "8001", "Zürich")) and ycl.body == "Plandeka, Firanka (Tautliner)"
    assert grupa.client == '"Grupa Transportowa" sp. z o.o.'                              # ocena „–” (brak) też nie wchodzi do nazwy
    assert (maplog.ldm, maplog.weight_t, maplog.price_eur) == (0.5, 0.04, 120.0)
    assert (magnus.load_date, magnus.unload_date) == (date(2026, 12, 31), date(2027, 1, 5))   # oferta na styczeń wklejona w grudniu to następny rok
    assert raw[3].start[0:2] == ("PL", "00-002") and raw[3].end == ("GB", "PE34 3AB", "King's Lynn")
    from ltl.ingest import parse_sources_report
    df, _ = parse_sources_report([("Timocom", txt)])                                       # cały potok: powtórzone oferty zostają jedną (×2), kolejność pól poprawna
    assert len(P.parse_orders(txt)) == 14 and len(df) == 12 and (df["source"] == "Timocom").all() and "Nie" not in set(df.client)
    assert (df.unload_date >= df.load_date).all()
    ycl_row = df[df.client == "YCL sp. z o.o."].iloc[0]
    assert (ycl_row.ldm, ycl_row.weight_t, ycl_row.price_eur) == (7.0, 7.0, 2200.0) and "×2" in ycl_row.defaults_used
    full = df[df.client == "Villart Logistic SL"].iloc[0]
    assert (full.ldm, full.weight_t, full.price_eur) == (13.6, 24.0, 3000.0)                # pełna naczepa: LDM 13,6 / 24 t (nie 24 LDM / 13,6 t)
    assert (df.ldm <= 15.6).all()                                                          # żadnego „24 LDM” z zamienionych kolumn


def test_ustawienia_wspolne_dla_wszystkich_formatow(tmp_path):
    """Koszty, kursy walut i reguły cen są jedne dla wszystkich kont i formatów (także w Kalkulatorze)."""
    from ltl import runtime
    from ltl import settings as cfg
    from ltl.storage import Store
    st_ = Store(tmp_path / "g.db")
    st_.save_format(cfg.DEFAULT_FORMAT, {"s_fuel": 2.2, "s_speed": 60.0, cfg.RULES_KEY: [{"Kraj": "CH", "Aktywna": True}]})
    st_.save_format("Ania", {"s_fuel": 1.1, "s_speed": 70.0})
    g = cfg.load_global(st_)                                    # pierwszy raz: przejmuje wartości formatu „Domyślny”
    assert g["s_fuel"] == 2.2 and g["s_gbp"] == 1.16 and g[cfg.RULES_KEY][0]["Kraj"] == "CH"
    rev = st_.global_settings_rev()
    assert rev and cfg.load_global(st_)["s_fuel"] == 2.2 and st_.global_settings_rev() == rev   # bez ponownego zapisu
    vals_ania = runtime.format_values(st_.get_format("Ania"), g)
    vals_def = runtime.format_values(st_.get_format(cfg.DEFAULT_FORMAT), g)
    assert vals_ania["s_fuel"] == vals_def["s_fuel"] == 2.2     # koszt wspólny, mimo innego w formacie Ani
    assert vals_ania["s_speed"] == 70.0 and vals_def["s_speed"] == 60.0     # prędkość nadal osobista
    new = st_.save_global_settings({**cfg.global_part(g), "s_fuel": 1.9})
    assert new != rev and runtime.format_values(st_.get_format("Ania"), cfg.load_global(st_))["s_fuel"] == 1.9


def test_poziomy_duplikatow_i_dokladnosc():
    from ltl import settings as cfg
    assert cfg.sanitize({})["s_dlevel"] == "Standard"
    assert cfg.sanitize({"s_dpre": 4, "s_dgeo2": 3.0, "s_dvar": 15.0, "s_dagg": False})["s_dlevel"] == "Łagodny"    # starszy format
    assert cfg.sanitize({"s_dpre": 2, "s_dgeo2": 7.0})["s_dlevel"] == "Własny"
    m = cfg.sanitize({"s_dlevel": "Mocny", "s_dvar": 10.0})
    assert m["s_dvar"] == 70.0 and m["s_dgeo2"] == 15.0         # poziom gotowy nadpisuje wartości szczegółowe
    c = cfg.sanitize({"s_dlevel": "Własny", "s_dvar": 10.0})
    assert c["s_dvar"] == 10.0
    assert cfg.sanitize({"s_ncheck": 27})["s_ncheck"] == 20 and cfg.sanitize({"s_ncheck": 33})["s_ncheck"] == 40


def test_jeden_model_odpoczynku_i_kursy_walut():
    from ltl.costs import CostParams, trip_time, weekly_rest_days
    from ltl.parsers import RawOrder, to_dataframe
    from ltl.schedule import ScheduleParams
    assert [weekly_rest_days(h) for h in (24, 45, 48, 49)] == [1.0, 2.0, 2.0, 3.0]
    assert ScheduleParams().weekly_rest_h == 45.0 and CostParams().weekly_rest_days == weekly_rest_days(45)
    a = trip_time(6000, 2, CostParams(weekly_rest_days=weekly_rest_days(24)))
    b = trip_time(6000, 2, CostParams(weekly_rest_days=weekly_rest_days(48)))
    assert b["days"] > a["days"]                                 # dłuższy odpoczynek tygodniowy = więcej dni w kosztach

    def raw(cur):
        return RawOrder(start=("GB", "E1", "London"), end=("DE", "10115", "Berlin"), price_eur=1000.0, currency=cur,
                        weight_t=5.0, ldm=6.0)
    gbp = to_dataframe([raw("GBP")], "Timocom", gbp_eur=1.25).iloc[0].price_eur
    chf = to_dataframe([raw("CHF")], "Timocom", chf_eur=1.10).iloc[0].price_eur
    assert gbp == 1250.0 and chf == 1100.0


def test_kalkulator_koszty_wspolne_i_poziom_duplikatow(tmp_path, monkeypatch):
    """Koszt zmieniony w jednej sesji jest widoczny w nowej (inny format); poziom duplikatów ustawia szczegóły."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from ltl.resources import store as Store          # ta sama baza, której używa aplikacja (zasób jest współdzielony w procesie)
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "w.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    app = str(Path(__file__).resolve().parent.parent / "app.py")
    from ltl.settings import load_global
    Store().save_global_settings({**load_global(Store()), "s_fxauto": False})        # kursy ręczne: pola kursów w Streamlicie są aktywne (przy kursach z NBP są wyszarzone)
    at = AppTest.from_file(app, default_timeout=180)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Techniczne" in (e.label or "") for e in at.sidebar.expander)          # tryb otwarty: sekcja techniczna widoczna
    assert at.number_input(key="s_dvar").disabled and at.number_input(key="s_dvar").value == 50.0     # „Standard”
    at.radio(key="s_dlevel").set_value("Mocny")
    at.number_input(key="s_fuel").set_value(2.5)
    at.number_input(key="s_gbp").set_value(1.3)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.number_input(key="s_dvar").value == 70.0
    g = Store().get_global_settings()
    assert g["s_fuel"] == 2.5 and g["s_gbp"] == 1.3
    Store().save_format("Ania", {"s_fuel": 1.0, "s_speed": 72.0})
    at2 = AppTest.from_file(app, default_timeout=180)
    at2.query_params["f"] = "Ania"
    at2.run()
    assert not at2.exception, [e.value for e in at2.exception]
    assert at2.number_input(key="s_fuel").value == 2.5 and at2.number_input(key="s_speed").value == 72.0
    assert at2.radio(key="s_dlevel").value == "Standard"                                 # poziom duplikatów jest osobisty
    Store().save_global_settings({**g, "s_fuel": 3.0})                                   # zmiana z innej sesji
    at.run()
    assert at.number_input(key="s_fuel").value == 3.0                                    # sesja ją podchwytuje


def test_cena_szacunkowa_tylko_gdy_przychod_nie_wiekszy_niz_2x_koszt():
    """Koszt zlecenia musi stanowić ponad 50% przychodu: droższy szacunek jest odrzucany jak brak ceny; ceny z ofert nie."""
    from ltl.costs import CostParams, operating_cost
    from ltl.pricing import limit_estimates_by_cost
    cost = CostParams()
    c500 = operating_cost(500, 2, cost, round_days=False)["total"]
    df = pd.DataFrame({
        "id": ["A", "B", "C", "D", "E"],
        "price_used_eur": [1.9 * c500, 2.1 * c500, 5000.0, 2.1 * c500, 2.1 * c500],
        "price_kind": ["szacunek", "szacunek", "oferta", "szacunek", "szacunek"],
        "price_note": [""] * 5, "exclusion": ["", "", "", "FTL", ""]})
    dist = pd.Series([500, 500, 500, 500, float("nan")])
    out = limit_estimates_by_cost(df, dist, cost, 2.0)
    assert out.price_kind.tolist() == ["szacunek", "brak", "oferta", "szacunek", "brak"]         # A ok, B za drogi, C z oferty, D już wykluczony,
    assert out.exclusion.tolist()[1].startswith("bez ceny: szacunek") and pd.isna(out.price_used_eur[1])   # E: szacunku bez dystansu nie da się sprawdzić
    assert "bez znanego dystansu" in out.exclusion.tolist()[4] and pd.isna(out.price_used_eur[4])
    assert out.exclusion.tolist()[3] == "FTL" and out.exclusion.tolist()[0] == ""
    assert limit_estimates_by_cost(df, dist, cost, 0).equals(df)                                # 0 = filtr wyłączony
    assert limit_estimates_by_cost(df, dist.fillna(500), cost, 3.0).price_kind.tolist() == df.price_kind.tolist()   # luźniejszy limit przepuszcza


def test_estimate_limit_counts_fuel_work_days_and_tolls_but_not_crossings_and_explains_itself():
    """Koszt do filtra to paliwo + dni pracy + opłaty drogowe; przeprawy (Eurotunel/prom, płatne tunele) go nie podnoszą. Odrzucony szacunek ma rozbicie kosztu."""
    from ltl.costs import CostParams, operating_cost
    from ltl.pricing import limit_estimates_by_cost
    plain = CostParams()
    with_fees = CostParams(channel_crossing_eur=900.0, alpine_tunnel_eur=900.0)
    c = operating_cost(800, 2, plain, round_days=False)
    assert abs(c["total"] - (c["fuel"] + c["labor"] + c["tolls"])) < 1e-9 and c["total"] == operating_cost(800, 2, with_fees, round_days=False)["total"]
    price = 2.0 * c["total"] + 1.0                                                              # tuż nad granicą 2 x koszt
    df = pd.DataFrame({"price_used_eur": [price, 2.0 * c["total"]], "price_kind": ["szacunek"] * 2, "price_note": ["", ""], "exclusion": ["", ""]})
    for cost in (plain, with_fees):                                                              # opłaty za przeprawy nie rozluźniają filtra
        out = limit_estimates_by_cost(df, pd.Series([800.0, 800.0]), cost, 2.0)
        assert out.price_kind.tolist() == ["brak", "szacunek"]                                   # dokładnie 2 x koszt jeszcze przechodzi, powyżej nie
    why = out.exclusion.iloc[0]
    assert "ponad 2 x koszt zlecenia" in why and f"paliwo {c['fuel']:.0f}" in why and f"praca {c['labor']:.0f}" in why and f"myto {c['tolls']:.0f}" in why


def test_estimate_limit_uses_prorated_work_days_not_rounded_up_days():
    """Zgłoszenie z użytkowania: FR 54200 -> DE 46562, 430 km, 8,57 LDM x 200 EUR/LDM = 1714 EUR przechodziło limit „2 x koszt”, bo koszt samego
    zlecenia liczył 2 pełne dni pracy (10,6 h > 9 h) = 600 EUR. Zlecenie w wariancie dzieli dni auta z innymi, więc dni liczą się proporcjonalnie
    do godzin (minimum jeden dzień): 430 km = 1,18 dnia, koszt ok. 640 EUR, limit ok. 1270 EUR."""
    from ltl.costs import CostParams, operating_cost, trip_time
    from ltl.pricing import limit_estimates_by_cost
    cost = CostParams()
    rounded, prorated = operating_cost(430, 2, cost), operating_cost(430, 2, cost, round_days=False)
    assert rounded["days"] == 2 and rounded["labor"] == 2 * cost.day_cost_eur                       # domyślne liczenie (trasa, Kalkulator) bez zmian
    assert abs(prorated["days"] - (430 / cost.avg_speed_kmh + 2 * cost.handling_h_per_stop) / cost.max_drive_h_day) < 1e-9
    assert 1.0 < prorated["days"] < 1.3 and prorated["total"] < rounded["total"]
    df = pd.DataFrame({"id": ["T465", "T152"], "price_used_eur": [1714.0, 900.0], "price_kind": ["szacunek", "oferta"],
                       "price_note": ["", ""], "exclusion": ["", ""]})
    out = limit_estimates_by_cost(df, pd.Series([430.0, 728.0]), cost, 2.0)
    assert out.price_kind.tolist() == ["brak", "oferta"] and pd.isna(out.price_used_eur.iloc[0])    # szacunek ok. 4 EUR/km odpada, cena z oferty zostaje
    assert "ponad 2 x koszt zlecenia" in out.exclusion.iloc[0] and f"praca {prorated['labor']:.0f}" in out.exclusion.iloc[0]
    # krótkie zlecenie: minimum to jeden pełny dzień, więc szacunki krótkiej trasy (300 / 500 EUR) przechodzą jak dotąd
    short = pd.DataFrame({"price_used_eur": [300.0, 500.0], "price_kind": ["szacunek"] * 2, "price_note": ["", ""], "exclusion": ["", ""]})
    assert trip_time(100, 2, cost, round_days=False)["days"] == 1 == trip_time(100, 2, cost)["days"]
    assert limit_estimates_by_cost(short, pd.Series([100.0, 120.0]), cost, 2.0).price_kind.tolist() == ["szacunek", "szacunek"]
    # pełne dni (np. 9 h pracy) liczą się tak samo w obu trybach, a więcej niż jeden dzień rośnie płynnie
    assert trip_time(65 * 5, 2, cost, round_days=False)["days"] == trip_time(65 * 5, 2, cost)["days"] == 1
    assert trip_time(65 * 10, 2, cost, round_days=False)["days"] < trip_time(65 * 10, 2, cost)["days"]


def test_offer_price_beats_estimate_in_duplicates_so_a_dropped_estimate_cannot_take_its_place():
    """Ta sama oferta z dwóch giełd: z ceną i bez ceny (szacunek). Prawdziwa cena zostaje, szacunek jest duplikatem - także wtedy, gdy szacunek jest wyższy
    (wcześniej wygrywał domysł, a gdy filtr kosztów go odrzucił, znikały oba zlecenia)."""
    from ltl.costs import CostParams
    from ltl.duplicates import DupParams
    from ltl.eligibility import FleetProfile
    from ltl.pipeline import analyze_orders
    base = dict(source="T", client="K", start_country="DE", start_postal="20095", start_city="", end_country="FR", end_postal="75001", end_city="",
                load_date=None, unload_date=None, weight_t=5.0, ldm=12.0, distance_km=300.0, load_type="LTL", vehicles="z naczepą", body="",
                extras="", description="", status="OK", defaults_used="")
    df = pd.DataFrame([dict(base, id="A", price_eur=None), dict(base, id="B", price_eur=250.0)])
    for ratio in (0.0, 2.0):                                                                    # bez filtra kosztów i z filtrem (12 LDM x stawka: szacunek ponad 2 x koszt 300 km)
        got, use, _ = analyze_orders(df.copy(), DEFAULT_RULES, True, FleetProfile(), DupParams(), CostParams(), ratio, _StubGeo())
        by = got.set_index("id")
        assert by.at["B", "price_kind"] == "oferta" and by.at["B", "exclusion"] == "" and use[got.id == "B"].all()
        assert by.at["A", "exclusion"].endswith("duplikat B") and not use[got.id == "A"].any()


def test_estimate_filter_uses_estimated_distance_when_offer_distance_is_zero():
    """Dystans 0 km z oferty (np. z edytora tabeli) to brak dystansu: filtr kosztów liczy wtedy z położenia kodów, a nie przepuszcza szacunku."""
    from ltl.costs import CostParams
    from ltl.duplicates import DupParams
    from ltl.eligibility import FleetProfile
    from ltl.pipeline import analyze_orders
    base = dict(source="T", client="K", start_country="DE", start_postal="20095", start_city="", end_country="FR", end_postal="75001", end_city="",
                load_date=None, unload_date=None, weight_t=5.0, ldm=8.0, load_type="LTL", vehicles="z naczepą", body="", extras="", description="",
                status="OK", defaults_used="", price_eur=None)
    cheap = CostParams(day_cost_eur=1.0, fuel_price_eur=0.01, toll_eur_per_km=0.0)             # koszt podróży prawie zero: każdy szacunek jest ponad limit

    def run(dist, cost):
        got, use, _ = analyze_orders(pd.DataFrame([dict(base, id="A", distance_km=dist)]), DEFAULT_RULES, True, FleetProfile(), DupParams(enabled=False),
                                     cost, 2.0, _StubGeo())
        return got.iloc[0], bool(use.iloc[0])
    for dist in (float("nan"), 0.0):
        row, used = run(dist, cheap)
        assert not used and row["price_kind"] == "brak" and "ponad 2 x koszt zlecenia" in row["exclusion"]       # 0 km nie omija filtra
        row, used = run(dist, CostParams())
        assert used and row["price_kind"] == "szacunek" and row["price_used_eur"] == 8.0 * 200.0               # zwykłe koszty: szacunek mieści się w limicie
    assert run(float("nan"), cheap)[0]["exclusion"] == run(0.0, cheap)[0]["exclusion"]                           # 0 km = brak dystansu


def test_no_estimated_price_above_the_cost_limit_ever_reaches_the_variants_random_orders():
    """Przegląd filtra: na losowych zleceniach (dystans z oferty, zero, brak; różne LDM i kraje) żadne zlecenie z ceną szacunkową ponad limit
    x (paliwo + dni pracy + myto) nie zostaje w zestawie do wariantów, a oferty z ceną nie są tym filtrem ruszane."""
    import random
    from ltl.costs import CostParams, operating_cost
    from ltl.duplicates import DupParams
    from ltl.eligibility import FleetProfile
    from ltl.pipeline import analyze_orders, distance_used
    from ltl.pricing import ShortRule
    rnd = random.Random(7)
    countries = ["DE", "FR", "IT", "PL", "NL", "BE", "CZ", "AT", "ES", "GB"]
    rows = []
    for i in range(300):
        a, b = rnd.sample(countries, 2)
        rows.append(dict(id=f"R{i}", source="T", client=f"K{i % 20}", start_country=a, start_postal=f"{rnd.randint(10, 99)}{rnd.randint(100, 999)}", start_city="",
                         end_country=b, end_postal=f"{rnd.randint(10, 99)}{rnd.randint(100, 999)}", end_city="", load_date=None, unload_date=None,
                         weight_t=round(rnd.uniform(1, 12), 1), ldm=round(rnd.uniform(0.5, 13), 1),
                         distance_km=rnd.choice([float("nan"), 0.0, float(rnd.randint(30, 400)), float(rnd.randint(400, 2400))]),
                         price_eur=float("nan") if rnd.random() < 0.7 else float(rnd.randint(150, 2800)), load_type="LTL", vehicles="z naczepą",
                         body="", extras="", description="", status="OK", defaults_used=""))
    df = pd.DataFrame(rows)
    cost = CostParams()
    for ratio in (2.0, 1.0, 3.0):
        got, use, _ = analyze_orders(df.copy(), DEFAULT_RULES, True, FleetProfile(), DupParams(), cost, ratio, _StubGeo(), short=ShortRule())
        d = distance_used(got)
        est = got[use & (got["price_kind"] == "szacunek")]
        assert len(est) > 20                                                                     # test naprawdę sprawdza szacunki
        for idx, r in est.iterrows():
            assert pd.notna(d[idx]) and d[idx] > 0
            assert r["price_used_eur"] <= ratio * operating_cost(float(d[idx]), 2, cost)["total"] + 1e-6, (ratio, r["id"])
        dropped = got[got["exclusion"].str.contains("ponad")]
        assert len(dropped) > 0 and not use[dropped.index].any()
        offers = got[(got["price_kind"] == "oferta") & ~got["exclusion"].str.contains("ponad")]
        assert not offers["exclusion"].str.contains("ponad").any()


def test_untrusted_offer_text_cannot_inject_formulas_or_html():
    """Nazwy firm i numery zleceń z ofert są niezaufane: w Excelu nie mogą być formułami, a w HTML-u znacznikami."""
    from openpyxl import Workbook
    from ltl import export
    from ltl.optimizer import Stop, Variant
    from ltl.variant_detail import route_chain_html
    ws = Workbook().active
    export._put(ws, 1, {c: "=HYPERLINK(\"http://zly.example\",\"x\")" for c in export.COLUMNS}, False)
    assert all(cell.data_type != "f" for cell in ws[1] if cell.value is not None)
    v = Variant(order_ids=["<img src=x onerror=alert(1)>"], stops=[Stop("<img src=x onerror=alert(1)>", "L", "DE", "<b>1</b>", "", 52.0, 13.0)],
                revenue=0, cost={}, profit=0, total_km=0, loaded_km=0, empty_km=0, detour_km=0, days=1, drive_h=0)
    html_out = route_chain_html(v)
    assert "<img" not in html_out and "&lt;img" in html_out and "<b>1" not in html_out


class _StubGeo:
    """Geokoder bez sieci: położenie wyliczane deterministycznie z kraju i kodu (część kodów „nieznana” -> środek kraju)."""
    def __init__(self):
        self.calls = 0

    def prefetch(self, pairs, progress=None):
        self.calls += 1
        if progress:
            progress(1, 1)
        return {"missing": 0}

    def locate(self, country, postal, city=""):
        h = sum(ord(ch) for ch in f"{country}{postal}")
        if h % 7 == 0:
            return 50.0, 10.0, "kraj"
        return 44.0 + (h % 40) / 5.0, 2.0 + (h % 53) / 4.0, "baza"

    def save(self):
        pass


@pytest.mark.parametrize("use_est,dup_on,agg,est_ratio,windows_off", [
    (True, True, True, 2.0, False), (False, True, True, 2.0, False), (True, False, False, 2.0, False),
    (True, True, False, 0.0, False), (True, True, True, 0.5, False)])
def test_shared_analysis_matches_the_original_streamlit_logic(use_est, dup_on, agg, est_ratio, windows_off):
    """``analyze_orders`` (używana przez Streamlit i API) daje dokładnie to, co dawny kod kroku 2 w calculator.py."""
    from ltl.costs import CostParams
    from ltl.duplicates import DupParams
    from ltl.eligibility import FleetProfile
    from ltl.pipeline import analyze_orders, classify_orders, geo_duplicates
    from ltl.sample import SAMPLE_TEXT
    from tests.ref_analysis import reference_analysis
    base = parse_orders(SAMPLE_TEXT)
    twins = base.iloc[:4].copy()                                      # bliźniacze oferty (duplikaty) z inną ceną i numerem
    twins["id"] = [f"X{i}" for i in range(len(twins))]
    twins["price_eur"] = [None, 700.0, None, 950.0]
    df = pd.concat([base, twins], ignore_index=True)
    args = (DEFAULT_RULES, use_est, FleetProfile(), DupParams(enabled=dup_on, city_match=agg, date_windows=agg, chain=agg),
            CostParams(), est_ratio)
    want, want_use, want_stats = reference_analysis(df.copy(), *args, _StubGeo())
    got, got_use, got_stats = analyze_orders(df.copy(), *args, _StubGeo())
    pd.testing.assert_frame_equal(got.reset_index(drop=True), want.reset_index(drop=True), check_dtype=False)
    assert got_use.tolist() == want_use.tolist() and got_stats == want_stats
    # wersje z pamięcią podręczną (jak w Streamlicie) podstawione przez parametry dają ten sam wynik
    hits = {"classify": 0, "geo": 0}

    def cached_classify(*a, **k):
        hits["classify"] += 1
        return classify_orders(*a, **k)

    def cached_geo(*a, **k):
        hits["geo"] += 1
        return geo_duplicates(*a, **k)
    hooked, hooked_use, _ = analyze_orders(df.copy(), *args, _StubGeo(), classify=cached_classify, geo_dups=cached_geo)
    pd.testing.assert_frame_equal(hooked.reset_index(drop=True), got.reset_index(drop=True), check_dtype=False)
    assert hits == {"classify": 1, "geo": 1}
    assert got_use.sum() < len(df)                                      # coś zostało wykluczone (kabotaż / duplikaty / brak ceny)


def test_existing_company_settings_get_defaults_for_the_short_route_rule(tmp_path):
    """Baza założona przed regułą krótkich tras ma wspólne ustawienia bez pól s_sh_*: dostają wartości domyślne (300 km, 300/500 EUR)."""
    from ltl.settings import load_global
    from ltl.storage import Store
    st = Store(str(tmp_path / "old.db"))
    st.save_global_settings({"s_fuel": 2.0, "s_day": 400.0})                                # dawny zapis: tylko część pól
    g = load_global(st)
    assert g["s_fuel"] == 2.0 and g["s_sh_on"] is True and g["s_sh_km"] == 300.0 and (g["s_sh_p1"], g["s_sh_p2"]) == (300.0, 500.0)
    assert (g["s_sh_from"], g["s_sh_split"], g["s_sh_to"]) == (1.0, 4.0, 11.9)


# ----------------------------------------------------------------- kolejność punktów trasy (route_order)
def _ro_plan(specs, waypoints=()):
    """specs: [(id, (lat, lon) załadunku, (lat, lon) rozładunku, LDM)] w kolejności jedno po drugim (L A, U A, L B, U B…)."""
    from ltl import workspace as ws
    p = ws.new_plan()
    for oid, s, e, ldm in specs:
        p["orders"].append(ws.clean_order(dict(id=oid, start_country="DE", start_postal="x", end_country="FR", end_postal="y", start_lat=s[0], start_lon=s[1],
                                               end_lat=e[0], end_lon=e[1], ldm=ldm, weight_t=ldm, price_eur=100)))
        p["stops"] += [{"kind": "L", "order_id": oid}, {"kind": "U", "order_id": oid}]
    for pos, (lat, lon) in waypoints:
        ws.add_waypoint(p, "DE", "00000", "Punkt", lat, lon, position=pos)
    return p


def _ro_valid(plan, perm, max_ldm=13.6, max_t=24.0):
    from ltl import route_order as ro
    omap = {o["id"]: o for o in plan["orders"]}
    seen, cl, cw = set(), 0.0, 0.0
    for i in perm:
        st = plan["stops"][i]
        if st["kind"] == "U" and not any(plan["stops"][j]["kind"] == "L" and plan["stops"][j]["order_id"] == st["order_id"] for j in seen):
            return False
        seen.add(i)
        if st["kind"] != "W":
            sign = 1 if st["kind"] == "L" else -1
            cl += sign * omap[st["order_id"]]["ldm"]
            cw += sign * omap[st["order_id"]]["weight_t"]
            if cl > max_ldm + 1e-9 or cw > max_t + 1e-9:
                return False
    return True


def test_route_order_finds_the_shortest_valid_order_like_a_full_search_and_respects_limits():
    import itertools

    from ltl import route_order as ro
    start = (52.5, 13.4)
    plan = _ro_plan([("A", (52.52, 13.40), (48.86, 2.35), 3), ("B", (51.34, 12.37), (48.27, 2.70), 3), ("C", (50.1, 8.7), (45.76, 4.84), 3)])
    n = len(plan["stops"])
    valid = [p for p in itertools.permutations(range(n)) if _ro_valid(plan, p)]
    brute = min(ro.sequence_length(plan, list(p), start) for p in valid)
    got = ro.best_orders(plan, start, 13.6, 24.0)
    assert got and abs(got[0][0] - brute) < 1e-6 and all(_ro_valid(plan, s) for _, s in got)
    assert [d for d, _ in got] == sorted(d for d, _ in got) and all(s != list(range(n)) for _, s in got)
    # zwracamy tylko kolejności krótsze niż obecna (bound); gdy obecna jest już najlepsza - pusta lista
    best = got[0][1]
    reordered = dict(plan, stops=[plan["stops"][i] for i in best])
    assert ro.best_orders(reordered, start, 13.6, 24.0, bound=ro.sequence_length(reordered, list(range(n)), start)) == []
    # naczepa: dwa ładunki po 8 LDM nie mogą jechać razem (16 > 13,6), więc żaden załadunek nie następuje przed rozładunkiem poprzedniego
    big = _ro_plan([("A", (52.52, 13.40), (48.86, 2.35), 8), ("B", (51.34, 12.37), (48.27, 2.70), 8)])
    for _, s in ro.best_orders(big, start, 13.6, 24.0):
        assert _ro_valid(big, s) and [big["stops"][i]["kind"] for i in s] in (["L", "U", "L", "U"],)


def test_route_order_keeps_extra_points_in_place_and_handles_many_orders():
    import random

    from ltl import route_order as ro
    start = (52.5, 13.4)
    plan = _ro_plan([("A", (52.52, 13.40), (48.86, 2.35), 2), ("B", (51.34, 12.37), (48.27, 2.70), 2)], waypoints=[(2, (50.0, 8.0))])
    wi = next(i for i, s in enumerate(plan["stops"]) if s["kind"] == "W")
    got = ro.best_orders(plan, start, 13.6, 24.0)
    assert got and all(s[wi] == wi for _, s in got) and all(_ro_valid(plan, s) for _, s in got)          # punkt dodatkowy na swojej pozycji
    rnd = random.Random(7)
    pts = [((rnd.uniform(46, 54), rnd.uniform(2, 20)), (rnd.uniform(46, 54), rnd.uniform(2, 20))) for _ in range(9)]
    many = _ro_plan([(f"O{i}", s, e, 1.0) for i, (s, e) in enumerate(pts)])                                 # 9 zleceń: poprawianie lokalne
    cur = ro.sequence_length(many, list(range(18)), start)
    res = ro.best_orders(many, start, 13.6, 24.0, bound=cur)
    assert res and res[0][0] < cur * 0.7 and _ro_valid(many, res[0][1])
    assert abs(ro.sequence_length(many, res[0][1], start) - res[0][0]) < 1e-6


def test_route_order_cheapest_insertion_matches_full_search():
    import itertools

    from ltl import route_order as ro
    from ltl import workspace as ws
    start = (52.5, 13.4)
    plan = _ro_plan([("A", (52.52, 13.40), (48.86, 2.35), 5), ("B", (51.34, 12.37), (48.27, 2.70), 5)], waypoints=[(1, (50.0, 8.0))])
    new = dict(start_lat=50.9, start_lon=7.0, end_lat=49.5, end_lon=3.0, ldm=6.0, weight_t=6.0)
    got = ro.cheapest_insertion(plan, new, start, 13.6, 24.0)
    n = len(plan["stops"])
    base = ro.sequence_length(plan, list(range(n)), start)
    best = None
    for i in range(n + 1):
        for k in range(i, n + 1):
            p2 = ws.new_plan()
            p2["orders"] = plan["orders"] + [ws.clean_order(dict(new, id="N", start_country="DE", start_postal="x", end_country="FR", end_postal="y", price_eur=1))]
            stops = [dict(s) for s in plan["stops"]]
            stops.insert(i, {"kind": "L", "order_id": "N"})
            stops.insert(k + 1, {"kind": "U", "order_id": "N"})
            p2["stops"] = stops
            if not _ro_valid(p2, list(range(len(stops)))):
                continue
            d = ro.sequence_length(p2, list(range(len(stops))), start) - base
            if best is None or d < best[0] - 1e-9:
                best = (d, i, k)
    assert got is not None and abs(got[0] - best[0]) < 1e-6 and got[1:] == best[1:]
    huge = dict(new, ldm=13.0, weight_t=13.0)                 # 13 LDM mieści się tylko tam, gdzie naczepa jest pusta (przed pierwszym załadunkiem, między zleceniami, na końcu)
    ins = ro.cheapest_insertion(plan, huge, start, 13.6, 24.0)
    assert ins is not None and ins[1] == ins[2] and ins[1] in (0, 3, 5)
    assert ro.cheapest_insertion(plan, dict(new, ldm=14.0), start, 13.6, 24.0) is None                        # 14 LDM nie zmieści się nigdzie


def test_timocom_full_paste_is_read_completely_and_repeats_are_collapsed():
    """Prawdziwa wklejka z Timocom (85 ofert, układ „data przed miejscem”): wszystkie oferty rozpoznane, powtórzenia (to samo ogłoszenie do 8 razy) zostają jedną ofertą z liczbą powtórzeń,
    daty rozładunku nie są przed załadunkiem, LDM i waga w kolejności, klient zawsze podany."""
    from pathlib import Path
    from ltl.ingest import parse_sources_report
    txt = (Path(__file__).parent / "data" / "timocom_wklejka_85.txt").read_text(encoding="utf-8")
    df, report = parse_sources_report([("Wklejony tekst", txt)], keep_fx=True, t_per_ldm=1.75, max_ldm=15.6, max_weight_t=26)
    assert report[0]["found"] == 85 and report[0]["kept"] == len(df) == 56 and (df["source"] == "Timocom").all()
    assert (df.unload_date >= df.load_date).all() and (df.client.fillna("") != "").all() and "Nie" not in set(df.client)
    assert (df.ldm <= 15.6).all() and (df.weight_t <= 28).all()                                   # żadnego „24 LDM / 13,6 t” z zamienionych kolumn
    le_meux = df[(df.client == '"Grupa Transportowa" sp. z o.o.') & (df.end_city == "Le Meux")]
    assert len(le_meux) == 1 and "×8 w danych" in le_meux.iloc[0].defaults_used                  # to samo ogłoszenie 8 razy = jedno zlecenie
    big = df[df.client == "Tovar-Log sp. z o.o."]
    assert len(big) == 2 and (big.status == "Za duże dla naczepy").all() and (big.weight_t > 26).all()      # 27,6 t nie mieści się w 26 t
    assert int(df.price_eur.notna().sum()) == 6 and df[df.client == "YCL sp. z o.o."].iloc[0].price_eur == 2200.0


def test_streamlit_and_react_simulators_agree_on_the_timocom_paste(tmp_path, monkeypatch):
    """Ten sam tekst z giełdy w Symulatorze Streamlit i w Symulatorze React (SimService): te same zlecenia, te same powody odrzuceń i te same warianty z tym samym zyskiem."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from ltl import sim_service
    from ltl.ingest import parse_sources_report
    from ltl.storage import Store
    monkeypatch.setenv("LTL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    monkeypatch.setenv("VALHALLA_URL", "http://127.0.0.1:9")                                       # brak silnika tras: oba interfejsy liczą ranking szacunkowo i szybko
    import streamlit as st
    st.cache_resource.clear()                                                                      # baza i geokoder z poprzednich testów (st.cache_resource żyje w procesie)
    st.cache_data.clear()
    txt = (Path(__file__).parent / "data" / "timocom_wklejka_85.txt").read_text(encoding="utf-8")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=300)
    at.query_params["w"] = "agree1234567"
    at.run()
    at.checkbox(key="opt_online").uncheck()
    at.text_area(key="raw_text").set_value(txt)
    next(b for b in at.button if "Szukaj" in (b.label or "")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    st_orders = at.session_state["current_orders"]
    df, _ = parse_sources_report([("Wklejony tekst", txt)], keep_fx=True, t_per_ldm=1.75, max_ldm=15.6, max_weight_t=26)
    assert len(st_orders) == len(df) == 56 and list(st_orders["id"]) == list(df["id"])          # to samo wczytanie
    svc = sim_service.SimService(Store(str(tmp_path / "t.db")), "http://127.0.0.1:9")
    an = svc.analyze(None, sim_service.frame_to_rows(df), online=False)
    assert an["summary"]["used"] == 7 and an["summary"]["excluded"] == 49
    res = svc.search(an["analysis_id"])
    got = {k: [("+".join(sorted(v["order_ids"])), round(v["profit"])) for v in res[k]["variants"]] for k in ("ltl", "ftl")}
    want_ftl = [("+".join(sorted(r.variant.order_ids)), round(r.ev["profit"])) for r in at.session_state["ranked_ftl"]["ranked"]]
    assert got["ftl"] == want_ftl and got["ftl"] and got["ltl"] == []


def test_timocom_whole_page_paste_skips_menu_filters_and_trailing_panel():
    """Cała strona Timocom wklejona razem z menu, filtrem wyszukiwania („Wyszukaj wzdłuż trasy: Tak”), nazwami kolumn i panelem szczegółów po liście: zlecenia czytane tak samo
    jak sama lista. Dawniej nagłówek szukano tylko w 30 pierwszych liniach, więc menu i filtry stawały się zleceniodawcą pierwszej oferty."""
    from ltl.parsers import parse_orders, parse_raw
    chrome = "\n".join(["[TC ID: 1](https://example.test/profile)", "[Znajdź fracht](https://example.test/search)", "Powierzchnie ładunkowe", "Magazyny", "Przetargi",
                        "Zablokuj pasek menu", "Znajdź fracht", "Wybierz szablon", "56218 Mülheim-Kärlich (180 km) ➔ 46-200 Kluczbork (180 km)", "Zapisane oferty",
                        "Filtr wyszukiwania", "Od:", "DE 56218 Mülheim-Kärlich (180 km)", "Do:", "PL 46-200 Kluczbork (180 km)", "Wyszukaj wzdłuż trasy:", "Tak", "Typy nadwozia:",
                        "Jumbo", "Firanka (Tautliner)", "Mega", "Ciężar:", "≤ 18 t", "Data załadunku:", "2026-12-18 - 2026-12-19", "Szukaj", "tylko nowe oferty",
                        "Ukryj zduplikowane oferty", "Resetuj filtr", "Zachowaj jako szablon", "automatyczne odświeżanie", "Powiadomienia o nowych ofertach", "01:00", "Wyświetl mapę",
                        "Firma", "Miejsce początkowe", "Miejsce docelowe", "km", "Typy nadwozia", "Opis pojazdu"])
    offers = ["Avanti Trucking Srl\n4,8\n18.12\nBE\n3600 \nGenk\n18.12\nDE\n45699 \nHerten\n169\n-\n1/1\n13,60\n12,00\nPlandeka, Mega\n-\nNie",
              "Spedition Koper GmbH\n5,0\n18.12 +3\nBE\n3600 \nGenk\n22.12\nDE\n95615 \nMarktredwitz\n613\n700,00 EUR\n1/1\n3,20\n5,10\nPlandeka, Jumbo\n-\nNie",
              "Schenker Deutschland AG\n5,0\n18.12 +3\nDE\n09306 \nZettlitz\n21.12\nDE\n14641 \nWustermark\n227\n-\n1/1\n2,80\n2,20\nPlandeka\nTablica A\nTak"]
    panel = "\n".join(["[Terms of use](https://example.test/terms)", "* 08606 Oelsnitz/Vogtl.", "* 14913 Jüterbog", "267km", "15,40m", "3,00t", "Oferty w obszarze mapy: 500 z 500",
                       "DE Oelsnitz/Vogtl. > DE Jüterbog", "Zapisz ofertę", "AT, 5660 Taxenbach", "Typ pojazdu", "Pojazd z przyczepą", "Typy nadwozia", "Jumbo", "Cena frachtu",
                       "Cena", "-", "Termin płatności", "30 dni", "Oblicz trasę", "Skontaktuj się"])
    only_list = parse_orders("\n".join(offers))
    whole = parse_orders(chrome + "\n" + "\n".join(offers) + "\n" + panel)
    assert len(parse_raw(chrome + "\n" + "\n".join(offers) + "\n" + panel)) == 3
    assert whole["client"].tolist() == only_list["client"].tolist() == ["Avanti Trucking Srl", "Spedition Koper GmbH", "Schenker Deutschland AG"]
    assert whole[["start_postal", "end_postal", "ldm", "weight_t", "distance_km", "price_eur"]].equals(only_list[["start_postal", "end_postal", "ldm", "weight_t", "distance_km", "price_eur"]])
    assert whole["price_eur"].tolist()[1] == 700.0 and whole["unload_date"].tolist()[1].isoformat() == only_list["unload_date"].tolist()[1].isoformat()
