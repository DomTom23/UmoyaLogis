"""Statusy tras Kalkulatora (robocza / w trakcie / zakończona): przejścia, blokady edycji, zamrożona migawka, archiwum do analiz i eksport."""
import io
import sqlite3

import pytest

pytest.importorskip("fastapi")

from api import app as api_app  # noqa: E402
from ltl import workspace as w  # noqa: E402
from ltl.storage import Store  # noqa: E402
from tests.test_api import _plan, client  # noqa: E402,F401  (fixture ``client``: auto WX 1 z jedną trasą roboczą T0 + T1)


def _plan2(prefix="K", price=900, start_postal="75001", end_postal="10115", unload="2026-12-08"):
    """Druga trasa: FR -> DE (zaczyna tam, gdzie kończy się trasa z ``_plan``)."""
    p = w.new_plan()
    p["orders"].append(w.clean_order({
        "id": f"{prefix}0", "client": "Inny", "start_country": "FR", "start_postal": start_postal, "end_country": "DE", "end_postal": end_postal,
        "ldm": 4, "weight_t": 6, "price_eur": price, "distance_km": 1000, "start_lat": 48.86, "start_lon": 2.35, "end_lat": 52.5, "end_lon": 13.4,
        "load_date": "2026-12-06", "unload_date": unload}))
    p["stops"] += [{"kind": "L", "order_id": f"{prefix}0"}, {"kind": "U", "order_id": f"{prefix}0"}]
    return p


def _fleet(c, vid):
    return c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]


def _done(c, vid):
    return c.get(f"/api/vehicles/{vid}/done?scope=group").json()["routes"]


def _status(c, rid, status, **body):
    return c.post(f"/api/routes/{rid}/status", json={"status": status, **body})


def test_old_database_gets_status_columns_and_existing_routes_stay_drafts(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE vehicles (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, note TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
            max_ldm REAL NOT NULL DEFAULT 13.6, max_weight_t REAL NOT NULL DEFAULT 24, start_country TEXT NOT NULL DEFAULT '', start_postal TEXT NOT NULL DEFAULT '',
            start_city TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL);
        CREATE TABLE routes (id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', vehicle_id INTEGER NOT NULL,
            code TEXT NOT NULL, seq INTEGER NOT NULL, active_variant_id INTEGER, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO vehicles (name, updated_at) VALUES ('Stare', '2026-01-01');
        INSERT INTO routes (scope, owner, vehicle_id, code, seq, created_at, updated_at) VALUES ('group', '', 1, 'TR-2026/01-0001', 1, '2026-01-01', '2026-01-01');
    """)
    conn.commit()
    conn.close()
    store = Store(str(path))                                   # migracja dopisuje kolumny i tabele archiwum
    [r] = store.list_routes("group", "", 1)
    assert r["status"] == "draft" and r["started_at"] is None and r["finished_at"] is None and r["finished_by"] == ""
    with store._conn() as c:
        tables = {t[0] for t in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"archive_routes", "archive_orders"} <= tables
    Store(str(path))                                           # drugie otwarcie nie wywala się na istniejących kolumnach


def test_routes_are_listed_in_driving_order_done_then_active_then_draft(client):
    _, store, vid = client
    r1 = store.list_routes("group", "", vid)[0]["id"]
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    r3, _ = store.create_route("group", "", vid, _plan2("C"), by="Jan")
    store.set_route_status(r3, "active", ("draft",), "Jan")
    assert [r["id"] for r in store.list_routes("group", "", vid)] == [r3, r1, r2]                     # w trakcie, potem robocze (wg seq)
    assert [r["id"] for r in store.list_routes("group", "", vid, status="draft")] == [r1, r2]
    store.set_route_status(r3, "draft", ("active",), "Jan")                                           # po zmianie statusu trasa ląduje na końcu swojej grupy
    assert [r["id"] for r in store.list_routes("group", "", vid)] == [r1, r2, r3]


def test_start_route_keeps_only_the_chosen_variant_visible_and_editable(client):
    c, store, vid = client
    route = _fleet(c, vid)[0]
    rid, v1 = route["route_id"], route["variant_id"]
    v2 = c.post(f"/api/routes/{rid}/variants", json={"copy_from": v1, "label": "Plan B"}).json()["variant_id"]
    assert [v["label"] for v in _fleet(c, vid)[0]["variants"]] == ["Wariant 1", "Plan B"] and _fleet(c, vid)[0]["status"] == "draft"
    assert _status(c, rid, "active", variant_id=v2).status_code == 200
    [started] = _fleet(c, vid)
    assert started["status"] == "active" and started["started_at"] and started["variant_id"] == v2 and started["active_variant_id"] == v2
    assert [v["id"] for v in started["variants"]] == [v2] and started["variants_hidden"] == 1          # drugi wariant jest schowany, nie usunięty
    ok = c.patch(f"/api/variants/{v2}/orders", json={"version": started["version"], "edits": [{"order_id": "T0", "client": "Nowy"}]})
    assert ok.status_code == 200                                                                      # wybrany wariant edytuje się dalej
    hidden = store.get_variant(v1)
    for call in (lambda: c.patch(f"/api/variants/{v1}/orders", json={"version": hidden["version"], "edits": [{"order_id": "T0", "client": "X"}]}),
                 lambda: c.post(f"/api/routes/{rid}/variants", json={"label": "Nowy"}),
                 lambda: c.post(f"/api/routes/{rid}/activate", json={"variant_id": v1}),
                 lambda: c.delete(f"/api/variants/{v2}"),
                 lambda: c.put(f"/api/variants/{v1}/label", json={"label": "Zmiana"})):
        r = call()
        assert r.status_code == 409 and r.json()["code"] == "locked"
    assert c.put(f"/api/variants/{v2}/label", json={"label": "Jedziemy tym"}).status_code == 200      # nazwa wybranego wariantu: można
    assert _fleet(c, vid)[0]["label"] == "Jedziemy tym"
    back = _status(c, rid, "draft")                                                                    # cofnięcie do roboczych przywraca wszystkie warianty
    assert back.status_code == 200
    [draft] = _fleet(c, vid)
    assert draft["status"] == "draft" and len(draft["variants"]) == 2 and draft["variants_hidden"] == 0 and draft["started_at"] is None


def test_empty_route_cannot_be_started_or_finished(client):
    c, store, vid = client
    rid, _ = store.create_route("group", "", vid, by="Jan")
    for status in ("active", "done"):
        r = _status(c, rid, status)
        assert r.status_code == 400 and "nie ma zleceń" in r.json()["message"]
    assert store.get_route(rid)["status"] == "draft"


def test_finish_route_freezes_numbers_and_writes_the_archive(client):
    c, store, vid = client
    [route] = _fleet(c, vid)
    rid = route["route_id"]
    assert _status(c, rid, "active").status_code == 200
    r = _status(c, rid, "done")
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert _fleet(c, vid) == []                                                                       # lista tras niezakończonych jest pusta
    [done] = _done(c, vid)
    assert done["status"] == "done" and done["finished_at"] and done["code"] == route["code"] and done["children"] == route["children"]
    assert done["cost"] == route["cost"] and done["row"] == route["row"]
    arc = c.get("/api/archive?orders=true").json()
    [rec] = arc["routes"]
    assert rec["code"] == route["code"] and rec["vehicle"] == "WX 1" and rec["n_orders"] == 2 and rec["variant_label"] == "Wariant 1"
    assert rec["revenue_eur"] == 2500 and rec["freight_eur"] == 2500 and rec["cost_eur"] == pytest.approx(route["cost"]["total"], abs=0.01)
    assert rec["profit_eur"] == pytest.approx(route["cost"]["profit"], abs=0.01) and rec["margin_pct"] == pytest.approx(rec["profit_eur"] / 2500 * 100, abs=0.1)
    assert rec["km"] == pytest.approx(route["route_info"]["km"], abs=1) and rec["routing_ok"] == 1 and rec["evaluated"] == 1
    assert rec["start_date"] == "2026-12-01" or rec["start_date"] is not None
    assert rec["finished_by"] == "—" and rec["started_at"] and rec["days"] == route["row"]["Dni trasy"]
    assert rec["assumptions"]["fuel_eur_l"] > 0
    [a, b] = arc["orders"]
    assert (a["order_id"], b["order_id"]) == ("T0", "T1") and a["pos"] == 1 and a["route_code"] == route["code"] and a["vehicle"] == "WX 1"
    assert a["from_city"] == "Berlin" and a["to_city"] == "Paryż" and a["price_eur"] == 1500 and a["total_eur"] == 1500 and a["pay_status"] == "nieopłacone"
    assert a["cost_eur"] == route["children"][0]["Koszt razem (€)"] and a["margin_eur"] == route["children"][0]["Marża łącznie (€)"]
    assert arc["totals"]["routes"] == 1 and arc["totals"]["revenue_eur"] == 2500 and arc["totals"]["orders"] == 2
    again = _status(c, rid, "done")                                                                   # druga próba zakończenia: konflikt statusu
    assert again.status_code == 409 and again.json()["code"] == "status"


def test_done_route_is_frozen_when_cost_rates_change_but_a_draft_follows_them(client):
    c, store, vid = client
    rid = _fleet(c, vid)[0]["route_id"]
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    before_draft = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]["cost"]["total"]
    assert _status(c, rid, "done").status_code == 200
    frozen = _done(c, vid)[0]
    assert c.put("/api/sim/settings", json={"values": {"s_fuel": 3.9, "s_toll": 0.4}}).status_code == 200      # wspólne stawki rosną
    assert _done(c, vid)[0]["cost"] == frozen["cost"] and _done(c, vid)[0]["row"] == frozen["row"]            # zakończona trasa się nie zmienia
    assert c.get("/api/archive").json()["routes"][0]["cost_eur"] == pytest.approx(frozen["cost"]["total"], abs=0.01)
    assert c.get(f"/api/variants/{frozen['variant_id']}").json()["cost"] == frozen["cost"]                    # także przy pojedynczym odczycie wariantu
    after_draft = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]["cost"]["total"]
    assert after_draft > before_draft                                                                         # robocza liczy się po nowych stawkach


def test_done_route_keeps_its_numbers_and_records_the_rates_when_nbp_rates_change(client, monkeypatch):
    """Kursy z NBP zmieniają ustawienia, ale zakończona trasa zostaje z liczbami z chwili zatwierdzenia (cena zleceń w trasach to EUR), a w archiwum jest zapis kursów z tej chwili."""
    from ltl import nbp
    c, store, vid = client
    rid = _fleet(c, vid)[0]["route_id"]
    assert c.put("/api/sim/settings", json={"values": {"s_pln": 4.25, "s_gbp": 1.16, "s_chf": 1.07}}).status_code == 200
    assert _status(c, rid, "done").status_code == 200
    frozen, arch0 = _done(c, vid)[0], c.get("/api/archive").json()["routes"][0]
    a = arch0["assumptions"]
    assert (a["pln_per_eur"], a["eur_per_gbp"], a["eur_per_chf"], a["fx_source"]) == (4.25, 1.16, 1.07, "ręcznie")          # kursy z chwili zatwierdzenia
    assert c.put("/api/sim/settings", json={"values": {"s_fxauto": True}}).status_code == 200
    table = [{"no": "246/A/NBP/2026", "effectiveDate": "2026-12-18", "rates": [{"code": "EUR", "mid": 4.5}, {"code": "GBP", "mid": 5.4}, {"code": "CHF", "mid": 4.8}]}]
    monkeypatch.setattr(nbp, "fetch_table", lambda timeout=10.0: nbp.parse_table(table))
    st = c.post("/api/sim/fx/refresh").json()
    assert st["rates"]["pln"] == 4.5 and st["table"] == "246/A/NBP/2026" and st["from_nbp"]
    assert c.get("/api/sim/settings").json()["values"]["s_pln"] == 4.5                                                       # ustawienia mają nowe kursy
    assert _done(c, vid)[0]["cost"] == frozen["cost"] and _done(c, vid)[0]["row"] == frozen["row"]                           # zakończona trasa bez zmian
    arch1 = c.get("/api/archive").json()["routes"][0]
    assert arch1["assumptions"]["pln_per_eur"] == 4.25 and arch1["assumptions"]["fx_source"] == "ręcznie" and arch1["cost_eur"] == arch0["cost_eur"]
    # robocza trasa nie traci arkusza z pamięci przy zmianie kursów (kursy nie są częścią podpisu arkusza)
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    first = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]["cost"]["total"]
    monkeypatch.setattr(nbp, "fetch_table", lambda timeout=10.0: nbp.parse_table([{**table[0], "no": "247/A/NBP/2026", "rates": [{"code": "EUR", "mid": 4.6}, {"code": "GBP", "mid": 5.4}, {"code": "CHF", "mid": 4.8}]}]))
    import time as _t
    monkeypatch.setattr(_t, "time", lambda: 4_000_000_000.0)                                                                 # omija ograniczenie „nie częściej niż co 30 s”
    assert c.post("/api/sim/fx/refresh").json()["rates"]["pln"] == 4.6
    assert [r for r in _fleet(c, vid) if r["route_id"] == r2][0]["cost"]["total"] == first


def test_done_route_accepts_payment_changes_only(client):
    c, store, vid = client
    rid = _fleet(c, vid)[0]["route_id"]
    assert _status(c, rid, "done").status_code == 200
    done = _done(c, vid)[0]
    v, ver = done["variant_id"], done["version"]
    ok = c.patch(f"/api/variants/{v}/orders", json={"version": ver, "edits": [{"order_id": "T0", "pay_status": "opłacone", "pay_term_days": 30, "dispatcher": "Ola",
                                                                                "note": "paczka dostarczona"}]})
    assert ok.status_code == 200 and ok.json()["version"] == ver + 1
    after = _done(c, vid)[0]
    kid = after["children"][0]
    assert kid["Płatność status"] == "opłacone" and kid["Termin płatności"] == "30 dni" and kid["Płatność do"] == "02.01.2027" and kid["Dyspozytor"] == "Ola"
    assert after["version"] == ver + 1 and after["cost"] == done["cost"] and after["row"] == done["row"]       # liczby nietknięte
    assert [o for o in after["orders"] if o["id"] == "T0"][0]["note"] == "paczka dostarczona"
    arc = c.get("/api/archive?orders=true").json()["orders"][0]
    assert arc["pay_status"] == "opłacone" and arc["pay_term_days"] == 30 and arc["pay_due"] == "2027-01-02" and arc["dispatcher"] == "Ola" and arc["note"] == "paczka dostarczona"
    assert after["updated_by"] == "—"
    for body in ({"order_id": "T0", "price_eur": 1}, {"order_id": "T0", "client": "X"}, {"order_id": "T0", "cancelled": True},
                 {"order_id": "T0", "pay_status": "opłacone", "extra_pay_eur": 50}):
        r = c.patch(f"/api/variants/{v}/orders", json={"version": ver + 1, "edits": [body]})
        assert r.status_code == 409 and r.json()["code"] == "locked", body
    stale = c.patch(f"/api/variants/{v}/orders", json={"version": ver, "edits": [{"order_id": "T0", "pay_status": "nieopłacone"}]})
    assert stale.status_code == 409 and stale.json()["code"] == "conflict"                                     # kontrola wersji działa jak zawsze


def test_done_route_blocks_structural_changes(client):
    c, store, vid = client
    route = _fleet(c, vid)[0]
    rid, v = route["route_id"], route["variant_id"]
    assert _status(c, rid, "done").status_code == 200
    ver = _done(c, vid)[0]["version"]
    calls = [
        lambda: c.post(f"/api/variants/{v}/orders", json={"version": ver, "manual": [{"client": "A", "start_country": "DE", "start_postal": "10115", "end_country": "FR",
                                                                                  "end_postal": "75001", "price_eur": 1}]}),
        lambda: c.delete(f"/api/variants/{v}/orders/T0?version={ver}"),
        lambda: c.put(f"/api/variants/{v}/stops", json={"version": ver, "order": [1, 0, 2, 3]}),
        lambda: c.put(f"/api/variants/{v}/settings", json={"version": ver, "label": "Inna", "note": "x"}),
        lambda: c.put(f"/api/variants/{v}/paid-sections", json={"version": ver, "sections": []}),
        lambda: c.post(f"/api/variants/{v}/clear", json={"version": ver}),
        lambda: c.patch(f"/api/variants/{v}/orders/T0/data", json={"version": ver, "fields": {"ldm": 3}}),
        lambda: c.put(f"/api/variants/{v}/label", json={"label": "Inna"}),
        lambda: c.post(f"/api/routes/{rid}/variants", json={"label": "Nowy"}),
        lambda: c.delete(f"/api/variants/{v}"),
        lambda: c.delete(f"/api/routes/{rid}"),
        lambda: c.post(f"/api/routes/{rid}/move", json={"delta": 1}),
        lambda: c.post(f"/api/routes/{rid}/reorder", json={"index": 0}),
    ]
    for i, call in enumerate(calls):
        r = call()
        assert r.status_code in (409, 400) and (r.status_code == 409 and r.json()["code"] in ("locked", "conflict")) or r.status_code == 400, (i, r.status_code, r.text)
        assert r.status_code == 409 and r.json()["code"] == "locked", (i, r.text)
    assert store.get_route(rid) is not None and _done(c, vid)[0]["version"] == ver                         # nic się nie zmieniło


def test_orders_cannot_be_moved_into_or_out_of_a_done_route(client):
    c, store, vid = client
    done_route = _fleet(c, vid)[0]
    r2, v2 = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    assert _status(c, done_route["route_id"], "done").status_code == 200
    dv = _done(c, vid)[0]
    other = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]
    out = c.post(f"/api/variants/{dv['variant_id']}/orders/T0/move", json={"to_variant": other["variant_id"], "version": dv["version"], "to_version": other["version"]})
    into = c.post(f"/api/variants/{other['variant_id']}/orders/B0/move", json={"to_variant": dv["variant_id"], "version": other["version"], "to_version": dv["version"]})
    assert out.status_code == 409 and out.json()["code"] == "locked" and into.status_code == 409 and into.json()["code"] == "locked"


def test_reopen_removes_the_route_from_the_archive_and_allows_editing_again(client):
    c, store, vid = client
    rid = _fleet(c, vid)[0]["route_id"]
    assert _status(c, rid, "done").status_code == 200 and len(c.get("/api/archive").json()["routes"]) == 1
    r = _status(c, rid, "draft")
    assert r.status_code == 200 and r.json()["status"] == "draft"
    assert c.get("/api/archive").json()["routes"] == [] and _done(c, vid) == []
    [route] = _fleet(c, vid)
    assert route["status"] == "draft" and route["finished_at"] is None
    assert c.patch(f"/api/variants/{route['variant_id']}/orders", json={"version": route["version"], "edits": [{"order_id": "T0", "price_eur": 1800}]}).status_code == 200
    assert _status(c, rid, "done").status_code == 200                                                    # ponowne zakończenie: nowe liczby w archiwum
    assert c.get("/api/archive").json()["routes"][0]["freight_eur"] == 2800
    assert _status(c, rid, "active").status_code == 200                                                  # z zakończonej wprost do „w trakcie”
    assert _fleet(c, vid)[0]["status"] == "active" and c.get("/api/archive").json()["routes"] == []
    assert c.delete(f"/api/routes/{rid}").status_code == 200                                             # w trakcie można usunąć (po potwierdzeniu w interfejsie)


def test_finish_needs_confirmation_when_the_route_is_only_approximate(client):
    c, store, vid = client
    svc = api_app.service()
    base = svc.ctx

    def straight(fmt):                                          # serwer tras niedostępny: odcinki liczone linią prostą
        cx = base(fmt)
        real = cx.get_route

        def get_route(v, vias):
            r = real(v, vias)
            r.straight_legs = list(range(len(r.legs)))
            r.error = "serwer tras nie odpowiada"
            return r
        cx.get_route = get_route
        return cx
    svc.ctx = straight
    rid = _fleet(c, vid)[0]["route_id"]
    r = _status(c, rid, "done")
    assert r.status_code == 409 and r.json()["code"] == "routing" and "linią prostą" in r.json()["message"]
    assert store.get_route(rid)["status"] == "draft" and c.get("/api/archive").json()["routes"] == []
    forced = _status(c, rid, "done", force=True)
    assert forced.status_code == 200
    assert c.get("/api/archive").json()["routes"][0]["routing_ok"] == 0                                  # w archiwum zostaje znacznik, że liczby są przybliżone


def test_next_route_starts_where_the_last_finished_route_ended(client):
    c, store, vid = client
    first = _fleet(c, vid)[0]
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    second = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]
    assert second["row"]["Skąd"] == "FR · Paryż" and second["start"]["source"] == "prev"                # robocza po roboczej: start = koniec poprzedniej
    assert _status(c, first["route_id"], "done").status_code == 200
    [second] = _fleet(c, vid)
    assert second["row"]["Skąd"] == "FR · Paryż" and second["start"]["source"] == "prev"                # po zakończeniu tej samej trasy nic się nie zmienia
    r3, _ = store.create_route("group", "", vid, _plan2("C", start_postal="10115", end_postal="75001"), by="Jan")
    store.set_route_status(r3, "active", ("draft",), "Jan")                                              # trasa w trakcie jest przed roboczymi: start następnej = jej koniec
    draft = [r for r in _fleet(c, vid) if r["route_id"] == r2][0]
    assert draft["row"]["Skąd"] == "DE · Paryż" and draft["start"]["source"] == "prev"                  # koniec trasy C (rozładunek DE 75001)
    [active] = [r for r in _fleet(c, vid) if r["route_id"] == r3]
    assert active["row"]["Skąd"] == "FR · Paryż" and active["status"] == "active"                       # w trakcie startuje po ostatnio zakończonej


def test_routes_are_reordered_only_inside_their_status_group(client):
    c, store, vid = client
    r1 = store.list_routes("group", "", vid)[0]["id"]
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    r3, _ = store.create_route("group", "", vid, _plan2("C"), by="Jan")
    store.set_route_status(r3, "active", ("draft",), "Jan")
    assert c.post(f"/api/routes/{r2}/reorder", json={"index": 0}).status_code == 200
    assert [r["id"] for r in store.list_routes("group", "", vid)] == [r3, r2, r1]                        # w trakcie zostaje przed roboczymi, robocze zamieniły się miejscami
    assert c.post(f"/api/routes/{r2}/move", json={"delta": 1}).status_code == 200
    assert [r["id"] for r in store.list_routes("group", "", vid, status="draft")] == [r1, r2]


def test_vehicle_overview_counts_unfinished_and_done_routes_separately(client):
    c, store, vid = client
    r2, _ = store.create_route("group", "", vid, _plan2("B"), by="Jan")
    assert _status(c, r2, "done").status_code == 200
    [veh] = [v for v in c.get("/api/vehicles?scope=group").json() if v["id"] == vid]
    assert veh["n_routes"] == 1 and veh["n_done"] == 1 and veh["n_orders"] == 2


def test_done_routes_do_not_block_the_pool_suggestions_and_are_listed_in_exports(client):
    c, store, vid = client
    svc = api_app.service()
    assert "T0" in svc.used_order_ids("group", "")
    assert _status(c, _fleet(c, vid)[0]["route_id"], "done").status_code == 200
    assert "T0" not in svc.used_order_ids("group", "")                                                   # numery zleceń z zakończonych tras nie wykluczają nowych ofert
    r = c.get(f"/api/vehicles/{vid}/export.xlsx?scope=group")
    assert r.status_code == 200
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(r.content))
    summary = wb["Podsumowanie"]
    assert [c_.value for c_ in summary[6]][:4] == ["Trasa", "Wariant", "Status", "Zleceń"]
    assert summary.cell(row=7, column=3).value == "zakończona"


def test_archive_filters_exports_and_scope(client):
    c, store, vid = client
    other = store.save_vehicle(name="WX 2", start_country="PL", start_postal="00-001", start_city="Warszawa")
    r1 = _fleet(c, vid)[0]["route_id"]
    r2, _ = store.create_route("group", "", other, _plan2("B"), by="Jan")
    assert _status(c, r1, "done").status_code == 200 and _status(c, r2, "done").status_code == 200
    everything = c.get("/api/archive").json()
    assert {r["vehicle"] for r in everything["routes"]} == {"WX 1", "WX 2"} and everything["totals"]["routes"] == 2
    assert [r["vehicle"] for r in c.get(f"/api/archive?vehicle_id={other}").json()["routes"]] == ["WX 2"]
    assert c.get("/api/archive?date_from=2999-01-01").json()["routes"] == []
    assert c.get("/api/archive?date_from=jutro").status_code == 422
    assert c.get("/api/archive?scope=personal", headers={"X-User": "Ala"}).json()["routes"] == []         # archiwum trybu osobistego jest osobne
    xlsx = c.get("/api/archive/export.xlsx")
    assert xlsx.status_code == 200 and "archiwum_tras_" in xlsx.headers["content-disposition"]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert wb.sheetnames == ["Trasy", "Zlecenia", "Kraje", "Założenia", "Informacje"]
    heads = [c_.value for c_ in wb["Trasy"][1]]
    assert {"Nr trasy", "Pojazd", "Przychód (€)", "Marża łącznie (€)", "Marża €/km"} <= set(heads)
    assert wb["Trasy"].max_row == 3 and wb["Zlecenia"].max_row == 4 and wb["Założenia"].max_row == 3
    rows = {row[heads.index("Pojazd")].value: row for row in wb["Trasy"].iter_rows(min_row=2)}
    assert rows["WX 1"][heads.index("Przychód (€)")].value == 2500
    orders = [[c_.value for c_ in row] for row in wb["Zlecenia"].iter_rows(min_row=1)]
    assert orders[0][:3] == ["Nr trasy", "Pojazd", "Nr zlecenia"]
    csv = c.get("/api/archive/export.csv?kind=orders").content.decode("utf-8-sig").splitlines()
    assert csv[0].startswith("Nr trasy;Pojazd;Nr zlecenia") and len(csv) == 4
    assert c.get("/api/archive/export.csv?kind=routes").text.startswith("﻿Nr trasy;Pojazd")
    assert c.get("/api/archive/export.csv?kind=nic").status_code == 422


def test_variant_label_is_editable_in_place_and_refreshes_the_cached_sheet(client):
    c, store, vid = client
    route = _fleet(c, vid)[0]
    v = route["variant_id"]
    assert c.put(f"/api/variants/{v}/label", json={"label": "  Przez   Wiedeń  "}).json() == {"label": "Przez Wiedeń"}
    assert c.get(f"/api/variants/{v}").json()["label"] == "Przez Wiedeń"                                  # nazwa nie podnosi wersji, więc arkusz z pamięci nie może jej zatrzymać
    fresh = _fleet(c, vid)[0]
    assert fresh["label"] == "Przez Wiedeń" and fresh["version"] == route["version"] and fresh["variants"][0]["label"] == "Przez Wiedeń"
    assert c.put(f"/api/variants/{v}/label", json={"label": "   "}).status_code == 400
    assert c.put("/api/variants/9999/label", json={"label": "X"}).status_code == 404


def test_store_refuses_new_variants_in_started_routes(client):
    _, store, vid = client
    rid = store.list_routes("group", "", vid)[0]["id"]
    store.set_route_status(rid, "active", ("draft",), "Jan")
    from ltl.storage import Locked, StatusConflict
    with pytest.raises(Locked):
        store.add_variant(rid, None, label="X")
    with pytest.raises(StatusConflict):                                                                   # zła zakładana wartość = konflikt statusu
        store.set_route_status(rid, "active", ("draft",), "Jan")
    with pytest.raises(StatusConflict):
        store.set_route_status(99999, "active", ("draft",), "Jan")


def test_status_change_is_checked_against_the_current_state(client):
    c, store, vid = client
    rid = _fleet(c, vid)[0]["route_id"]
    assert _status(c, rid, "done").status_code == 200
    assert _status(c, rid, "done").status_code == 409                                                     # już zakończona
    assert _status(c, rid, "bogus").status_code == 422
    assert _status(c, 99999, "active").status_code == 404                                                 # nieistniejąca trasa


def test_finish_refuses_a_snapshot_when_the_plan_changed_meanwhile(client):
    c, store, vid = client
    svc = api_app.service()
    route = _fleet(c, vid)[0]
    real = svc.base_sheet

    def racing(ctx, vehicle, rt, vrow, prev):
        sheet = real(ctx, vehicle, rt, vrow, prev)
        row = store.get_variant(vrow["id"])
        store.save_variant(vrow["id"], row["data"], row["version"], "Ola")                # ktoś zapisał plan, gdy liczyliśmy arkusz
        return sheet
    svc.base_sheet = racing
    r = _status(c, route["route_id"], "done")
    assert r.status_code == 409 and r.json()["code"] == "conflict"                         # migawka nie odpowiada zapisanemu planowi - nie trafia do archiwum
    assert store.get_route(route["route_id"])["status"] == "draft" and c.get("/api/archive").json()["routes"] == []
    svc.base_sheet = real
    assert _status(c, route["route_id"], "done").status_code == 200                        # ponowna próba po odświeżeniu przechodzi


def test_done_route_can_be_copied_as_a_new_draft_and_vehicle_delete_clears_the_archive(client):
    c, store, vid = client
    route = _fleet(c, vid)[0]
    assert _status(c, route["route_id"], "done").status_code == 200
    done = _done(c, vid)[0]
    r = c.post(f"/api/variants/{done['variant_id']}/copy?scope=group", json={"to_scope": "group"})       # „Kopiuj jako nową trasę roboczą”
    assert r.status_code == 200
    [copy] = _fleet(c, vid)
    assert copy["status"] == "draft" and copy["route_id"] == r.json()["route_id"] and [k["order_id"] for k in copy["children"]] == ["T0", "T1"]
    assert len(c.get("/api/archive").json()["routes"]) == 1                                              # kopia nie rusza archiwum
    store.delete_vehicle(vid)
    with store._conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM archive_routes").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM archive_orders").fetchone()[0] == 0


def test_driver_is_saved_in_the_archive_and_can_be_corrected_after_finishing(client):
    c, store, vid = client
    [route] = _fleet(c, vid)
    rid = route["route_id"]
    assert c.put(f"/api/routes/{rid}/driver", json={"driver": "Jan Kowalski"}).status_code == 200
    assert _status(c, rid, "done").status_code == 200
    [rec] = c.get("/api/archive").json()["routes"]
    assert rec["driver"] == "Jan Kowalski"                                                           # kierowca zapisany w archiwum przy zakończeniu
    assert _done(c, vid)[0]["driver"] == "Jan Kowalski" and _done(c, vid)[0]["row"]["Kierowca"] == "Jan Kowalski"
    assert c.put(f"/api/routes/{rid}/driver", json={"driver": "Adam Nowak"}).status_code == 200       # poprawka po zakończeniu (kierowcę wolno zmienić)
    assert c.get("/api/archive").json()["routes"][0]["driver"] == "Adam Nowak" and _done(c, vid)[0]["driver"] == "Adam Nowak"
    assert c.get("/api/archive/export.csv?kind=routes").content.decode("utf-8-sig").splitlines()[0].count("Kierowca") == 1
    assert _status(c, rid, "draft").status_code == 200 and _fleet(c, vid)[0]["driver"] == "Adam Nowak"   # wznowiona trasa zachowuje kierowcę
