"""Testy API Kalkulatora (FastAPI): lista tras z tabelą arkusza, edycje z kontrolą wersji, trasy i warianty."""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api import app as api_app  # noqa: E402
from ltl import workspace as w  # noqa: E402
from ltl.routing import Leg, RouteResult  # noqa: E402
from ltl.storage import Store  # noqa: E402


def _plan():
    p = w.new_plan()
    for i, price in enumerate((1500, 1000)):
        p["orders"].append(w.clean_order({
            "id": f"T{i}", "client": "Klient", "start_country": "DE", "start_postal": "10115", "end_country": "FR",
            "end_postal": "75001", "ldm": 5, "weight_t": 8, "price_eur": price, "distance_km": 1000,
            "start_lat": 52.5, "start_lon": 13.4, "end_lat": 48.86, "end_lon": 2.35 + i * 0.01,
            "load_date": "2026-12-01", "unload_date": "2026-12-03"}))
        p["stops"] += [{"kind": "L", "order_id": f"T{i}"}, {"kind": "U", "order_id": f"T{i}"}]
    return p


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setenv("LTL_GEOCACHE_PATH", str(tmp_path / "g.json"))
    store = Store(str(tmp_path / "t.db"))
    svc = api_app.reset_service(store)

    def fake_ctx(fmt):                       # trasy "po drogach" z atrapy: proste odcinki 1,2 x linia prosta
        c = type(svc).ctx(svc, fmt)

        def get_route(v, vias):
            from ltl.geo import haversine_km
            legs = []
            for a, b in zip(v.stops, v.stops[1:]):
                km = float(haversine_km(a.lat, a.lon, b.lat, b.lon)) * 1.2
                legs.append(Leg(km=km, hours=km / 65, shape=[(a.lat, a.lon), (b.lat, b.lon)], maneuvers=[]))
            return RouteResult(legs=legs, provider="test", is_real=True)
        c.get_route = get_route
        c.geocode = lambda country, postal: (52.5, 13.4)
        c.place = lambda country, postal: {"10115": "Berlin", "75001": "Paryż"}.get(postal, "")
        return c
    svc.ctx = fake_ctx
    vid = store.save_vehicle(name="WX 1", start_country="PL", start_postal="62-800", start_city="Kalisz")
    store.create_route("group", "", vid, _plan(), by="Jan")
    return TestClient(api_app.app), store, vid


def test_fleet_returns_route_and_order_rows(client):
    c, _, vid = client
    r = c.get(f"/api/vehicles/{vid}/fleet?scope=group")
    assert r.status_code == 200
    [route] = r.json()["routes"]
    assert route["code"].startswith("TR-") and route["evaluated"] and len(route["children"]) == 2
    row, kids = route["row"], route["children"]
    assert row["Frachty (€)"] == 2500 and row["Skąd"] == "PL · Kalisz" and row["Dokąd"] == "FR · Paryż"
    assert kids[0]["Nr trasy/zlecenia"].endswith("-01") and kids[0]["Skąd"] == "DE · Berlin" and kids[0]["order_id"] == "T0"
    assert route["cost"]["total"] > 0 and route["route_info"]["provider"] == "test"
    assert [v["label"] for v in route["variants"]] == ["Wariant 1"]
    for k in kids:                                                                       # koszty każdego zlecenia: udział wg km, spójny z marżą zlecenia
        assert k["Koszt razem (€)"] > 0 and k["Paliwo (€)"] > 0 and abs(k["Łącznie (€)"] - k["Koszt razem (€)"] - k["Marża łącznie (€)"]) < 0.02
    assert abs(route["cost"]["orders_total"] - sum(k["Koszt razem (€)"] for k in kids)) < 0.02 and route["cost"]["orders_total"] <= route["cost"]["total"] + 0.02


def test_edit_orders_versioned_and_conflict(client):
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    vid_, ver = route["variant_id"], route["version"]
    r = c.patch(f"/api/variants/{vid_}/orders", headers={"X-User": "Ala"}, json={
        "version": ver, "edits": [{"order_id": "T0", "price_eur": 1700, "pay_status": "opłacone", "pay_term_days": 45,
                                   "cancelled": False, "dispatcher": "Ala"}]})
    assert r.status_code == 200 and r.json()["version"] == ver + 1
    kid = c.get(f"/api/variants/{vid_}").json()["children"][0]
    assert kid["Frachty (€)"] == 1700 and kid["Płatność status"] == "opłacone" and kid["Termin płatności"] == "45 dni"
    assert kid["Płatność do"] == "17.01.2027"
    stale = c.patch(f"/api/variants/{vid_}/orders", json={"version": ver, "edits": [{"order_id": "T0", "client": "X"}]})
    assert stale.status_code == 409 and stale.json()["code"] == "conflict" and stale.json()["current"]["updated_by"] == "Ala"
    # anulowanie: tylko dodatkowe wynagrodzenie
    new = c.get(f"/api/variants/{vid_}").json()["version"]
    c.patch(f"/api/variants/{vid_}/orders", json={"version": new, "edits": [{"order_id": "T0", "cancelled": True, "extra_pay_eur": 200}]})
    sheet = c.get(f"/api/variants/{vid_}").json()
    assert sheet["children"][0]["Łącznie (€)"] == 200 and sheet["row"]["Łącznie (€)"] == 1200


def test_paid_sections_routes_and_variants(client):
    c, store, vid = client
    sheet = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    vid_ = sheet["variant_id"]
    r = c.put(f"/api/variants/{vid_}/paid-sections", json={"version": sheet["version"],
                                                          "sections": [{"kind": "Prom", "name": "Dover-Calais", "cost_eur": 120}]})
    assert r.status_code == 200
    s2 = c.get(f"/api/variants/{vid_}").json()
    assert s2["paid_sections"][0]["cost_eur"] == 120 and s2["row"]["Prom/tunel (€)"] >= 120
    # warianty: kopia, aktywacja, usuwanie
    rid = sheet["route_id"]
    nv = c.post(f"/api/routes/{rid}/variants", json={"copy_from": vid_}).json()["variant_id"]
    assert c.post(f"/api/routes/{rid}/activate", json={"variant_id": nv}).status_code == 200
    fleet = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    assert fleet["variant_id"] == nv and [v["active"] for v in fleet["variants"]] == [False, True]
    assert c.delete(f"/api/variants/{nv}").status_code == 200
    assert c.delete(f"/api/variants/{vid_}").status_code == 409                       # ostatni wariant zostaje
    # trasy: nowa, przesunięcie, usunięcie; kolejna trasa zaczyna się tam, gdzie skończyła poprzednia
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    routes = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert len(routes) == 2 and routes[1]["row"]["Skąd"] == "FR · Paryż"
    assert c.post(f"/api/routes/{new['route_id']}/move", json={"delta": -1}).status_code == 200
    assert c.delete(f"/api/routes/{new['route_id']}").status_code == 200


def test_personal_scope_needs_name_and_isolates(client):
    c, store, vid = client
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=personal").status_code == 400
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=personal", headers={"X-User": "Ania"}).json()["routes"] == []
    c.post(f"/api/vehicles/{vid}/routes?scope=personal", headers={"X-User": "Ania"})
    assert len(c.get(f"/api/vehicles/{vid}/fleet?scope=personal", headers={"X-User": "ania"}).json()["routes"]) == 1
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=personal", headers={"X-User": "Ewa"}).json()["routes"] == []


def test_map_and_pool(client):
    import pandas as pd
    c, store, vid = client
    vid_ = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]["variant_id"]
    m = c.get(f"/api/variants/{vid_}/map").json()
    assert len(m["stops"]) == 5 and len(m["legs"]) == 4                          # start + 2 x (załadunek, rozładunek)
    store.save_pool("Domyślny", pd.DataFrame([{"id": "Z9", "client": "N", "start_country": "DE", "start_postal": "20095",
                                              "end_country": "FR", "end_postal": "75001", "start_lat": 53.5, "start_lon": 10.0,
                                              "end_lat": 48.8, "end_lon": 2.3, "ldm": 3.0, "weight_t": 4.0, "price_eur": 800.0}]))
    assert c.get("/api/pool").json()["orders"][0]["id"] == "Z9"
    ver = c.get(f"/api/variants/{vid_}").json()["version"]
    assert c.post(f"/api/variants/{vid_}/orders", json={"version": ver, "order_ids": ["Z9"]}, headers={"X-User": "Ala"}).status_code == 200
    assert [k["order_id"] for k in c.get(f"/api/variants/{vid_}").json()["children"]] == ["T0", "T1", "Z9"]


def test_map_has_step_numbers_leg_info_and_totals(client):
    """Mapa Kalkulatora: numery kroków jak w Symulatorze (S, 1, 2…), opis odcinków (km, godziny, narastająco) i podsumowanie trasy."""
    c, store, vid = client
    vid_ = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]["variant_id"]
    m = c.get(f"/api/variants/{vid_}/map").json()
    assert [s["step"] for s in m["stops"]] == ["S", "1", "2", "3", "4"]
    assert len(m["leg_info"]) == len(m["legs"]) == 4
    first, last = m["leg_info"][0], m["leg_info"][-1]
    assert first["from_step"] == "S" and first["to_step"] == "1" and first["from"] and first["to"]
    assert max(x["km"] for x in m["leg_info"]) > 0 and max(x["h"] for x in m["leg_info"]) > 0
    assert first["loaded"] is False                                              # z bazy do pierwszego załadunku jedziemy pusto
    assert last["cum_km"] == pytest_approx(m["totals"]["km"], 1.0) and last["cum_h"] == pytest_approx(m["totals"]["h"], 0.1)
    assert abs(m["totals"]["loaded_km"] + m["totals"]["empty_km"] - m["totals"]["km"]) < 0.5
    assert m["totals"]["peak_ldm"] > 0 and m["totals"]["max_ldm"] == 15.6
    assert all(s["ldm_after"] >= 0 for s in m["stops"]) and m["stops"][-1]["ldm_after"] == 0     # po ostatnim rozładunku naczepa jest pusta
    assert m["stops"][1]["arrive"] and m["stops"][1]["depart"]


def pytest_approx(x, tol):
    import pytest
    return pytest.approx(x, abs=tol)


def test_manual_order_is_checked_against_the_vehicle_capacity(client):
    """Ręcznie dodane zlecenie: za duży ładunek daje ostrzeżenie od razu w odpowiedzi, a brak LDM i wagi = cała naczepa (nie 0 / 0)."""
    c, store, vid = client
    vid_ = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]["variant_id"]
    ver = c.get(f"/api/variants/{vid_}").json()["version"]
    base = {"id": "M1", "client": "X", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
            "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3, "price_eur": 500.0, "ldm": 20.0, "weight_t": 5.0}
    r = c.post(f"/api/variants/{vid_}/orders", json={"version": ver, "manual": [base]}, headers={"X-User": "Ala"}).json()
    assert any("Przeładowanie naczepy" in p and "LDM" in p for p in r["problems"])
    ver = r["version"]
    empty = {**base, "id": "M2", "ldm": None, "weight_t": None}
    r = c.post(f"/api/variants/{vid_}/orders", json={"version": ver, "manual": [empty]}, headers={"X-User": "Ala"}).json()
    row = next(k for k in c.get(f"/api/variants/{vid_}").json()["children"] if k["order_id"] == "M2")
    assert row["LDM"] == 13.6                                                    # brak LDM i wagi: przyjęto całą naczepę

# ---------------------------------------------------------------- konta i logowanie
def test_accounts_setup_login_identity_and_admin(client, monkeypatch):
    from ltl.accounts import Accounts
    Accounts.reset_locks()
    c, store, vid = client
    assert c.get("/api/session").json()["mode"] == "open"
    monkeypatch.setenv("APP_PASSWORD", "serwer-1")
    assert c.get("/api/session").json()["mode"] == "setup"
    assert c.get("/api/vehicles").status_code == 401 and c.get("/api/vehicles").json()["detail"]["code"] == "setup"
    bad = c.post("/api/setup", json={"setup_password": "zle", "username": "andrzej", "display_name": "Andrzej Oleksy", "password": "haslo1234"})
    assert bad.status_code == 400
    ok = c.post("/api/setup", json={"setup_password": "serwer-1", "username": "andrzej", "display_name": "Andrzej Oleksy", "password": "haslo1234"})
    assert ok.status_code == 200 and "ltl_session" in c.cookies                      # po założeniu konta od razu zalogowany
    s = c.get("/api/session").json()
    assert s["mode"] == "login" and s["user"]["role"] == "admin" and s["user"]["format_name"] == "Andrzej Oleksy"
    assert "Andrzej Oleksy" in c.get("/api/config").json()["formats"] and c.get("/api/config").json()["format"] == "Andrzej Oleksy"
    # tożsamość z konta: podpis zmiany i dyspozytor, nagłówek X-User jest ignorowany
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group", headers={"X-User": "Ktos Inny"}).json()["routes"][0]
    pool = [{"id": "Z1", "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
             "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3, "ldm": 3.0, "weight_t": 4.0, "price_eur": 800.0}]
    import pandas as pd
    store.save_pool("Andrzej Oleksy", pd.DataFrame(pool))
    r = c.post(f"/api/variants/{route['variant_id']}/orders", headers={"X-User": "Ktos Inny"},
               json={"version": route["version"], "order_ids": ["Z1"], "format": "Andrzej Oleksy"})
    assert r.status_code == 200
    sheet = c.get(f"/api/variants/{route['variant_id']}").json()
    assert sheet["updated_by"] == "Andrzej Oleksy" and sheet["children"][-1]["Dyspozytor"] == "Andrzej Oleksy"
    # administrator zakłada konto użytkownika; zwykły użytkownik nie ma dostępu do kont
    assert c.post("/api/users", json={"username": "ania", "display_name": "Ania Góral", "password": "haslo5678"}).status_code == 200
    assert c.post("/api/users", json={"username": "ania", "display_name": "X", "password": "haslo5678"}).status_code == 400   # login zajęty
    c.post("/api/logout")
    assert c.get("/api/vehicles").status_code == 401
    assert c.post("/api/login", json={"username": "ania", "password": "zle"}).status_code == 401
    assert c.post("/api/login", json={"username": "ANIA", "password": "haslo5678"}).status_code == 200      # login bez rozróżniania wielkości liter
    assert c.get("/api/users").status_code == 403
    # plan osobisty Ani jest niedostępny dla innych (nawet po numerze trasy)
    mine = c.post(f"/api/vehicles/{vid}/routes?scope=personal").json()
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=personal").json()["routes"][0]["route_id"] == mine["route_id"]
    c.post("/api/logout")
    c.post("/api/login", json={"username": "andrzej", "password": "haslo1234"})
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=personal").json()["routes"] == []
    assert c.delete(f"/api/routes/{mine['route_id']}").status_code == 403
    assert c.get(f"/api/variants/{mine['variant_id']}").status_code == 403
    # zmiana hasła wymaga starego; blokada po serii błędnych prób
    assert c.post("/api/me/password", json={"old_password": "zle", "new_password": "nowehaslo1"}).status_code == 400
    assert c.post("/api/me/password", json={"old_password": "haslo1234", "new_password": "nowehaslo1"}).status_code == 200
    Accounts.reset_locks()
    for _ in range(5):
        c.post("/api/login", json={"username": "ania", "password": "zle"})
    locked = c.post("/api/login", json={"username": "ania", "password": "haslo5678"})
    assert locked.status_code == 401 and "Zbyt wiele" in locked.json()["detail"]["message"]
    Accounts.reset_locks()
    # wylogowanie z adresem powrotu: tylko ta sama nazwa hosta
    r = c.get("/api/logout?next=http://testserver:8501/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "http://testserver:8501/"
    assert c.get("/api/logout?next=http://evil.example/", follow_redirects=False).headers["location"] == "/"


def test_api_registration_flows(client, monkeypatch):
    from ltl.accounts import Accounts
    Accounts.reset_locks()
    c, store, vid = client
    monkeypatch.setenv("APP_PASSWORD", "firma-1")
    assert c.post("/api/register", json={"username": "x", "display_name": "X", "password": "haslo1234"}).status_code == 400   # brak administratora
    c.post("/api/setup", json={"setup_password": "firma-1", "username": "adm", "display_name": "Adm", "password": "haslo1234"})
    s = c.get("/api/session").json()
    assert s["registration"] == "code" and s["pending_count"] == 0                       # domyślnie kod firmy (jest APP_PASSWORD)
    assert c.put("/api/settings/registration", json={"mode": "approval"}).status_code == 200
    c.post("/api/logout")
    assert c.get("/api/session").json()["registration"] == "approval"                 # ekran logowania widzi tryb
    # tryb z zatwierdzeniem: konto czeka, logowanie odrzucone z komunikatem
    r = c.post("/api/register", json={"username": "jan", "display_name": "Jan K", "password": "haslo5678"})
    assert r.status_code == 200 and r.json()["pending"] is True and "ltl_session" not in c.cookies
    bad = c.post("/api/login", json={"username": "jan", "password": "haslo5678"})
    assert bad.status_code == 401 and "zatwierdzenie" in bad.json()["detail"]["message"]
    # administrator widzi oczekujące, zatwierdza jedno i odrzuca drugie
    c.post("/api/register", json={"username": "ola", "display_name": "Ola", "password": "haslo5678"})
    c.post("/api/login", json={"username": "adm", "password": "haslo1234"})
    assert c.get("/api/session").json()["pending_count"] == 2
    users = {u["username"]: u for u in c.get("/api/users").json()}
    assert users["jan"]["pending"] is True
    assert c.patch(f"/api/users/{users['jan']['id']}", json={"active": True}).json()["pending"] is False
    assert c.delete(f"/api/users/{users['ola']['id']}/pending").status_code == 200
    assert c.delete(f"/api/users/{users['jan']['id']}/pending").status_code == 400      # zatwierdzonych nie odrzucamy
    # tryb z kodem: zły kod = 400, dobry = konto aktywne i zalogowane
    assert c.get("/api/settings/registration").json() == {"mode": "approval", "code_set": True, "pending_count": 0}
    assert c.put("/api/settings/registration", json={"mode": "code"}).status_code == 200
    assert c.put("/api/settings/registration", json={"mode": "zly"}).status_code == 400
    c.post("/api/logout")
    assert c.post("/api/register", json={"username": "ewa", "display_name": "Ewa", "password": "haslo5678", "code": "zly"}).status_code == 400
    ok = c.post("/api/register", json={"username": "ewa", "display_name": "Ewa Nowak", "password": "haslo5678", "code": "firma-1"})
    assert ok.status_code == 200 and ok.json()["pending"] is False and "ltl_session" in c.cookies
    me = c.get("/api/session").json()["user"]
    assert me["role"] == "user" and me["display_name"] == "Ewa Nowak"
    assert c.get("/api/settings/registration").status_code == 403                          # zwykły użytkownik nie zmienia trybu
    # tryb wyłączony
    c.post("/api/logout")
    c.post("/api/login", json={"username": "adm", "password": "haslo1234"})
    c.put("/api/settings/registration", json={"mode": "closed"})
    c.post("/api/logout")
    assert c.get("/api/session").json()["registration"] == "closed"
    assert c.post("/api/register", json={"username": "x1", "display_name": "X", "password": "haslo5678", "code": "firma-1"}).status_code == 400
    Accounts.reset_locks()


# ---------------------------------------------------------------- kolejność punktów, punkty dodatkowe/pośrednie, dane zleceń
def test_stops_waypoints_vias_order_data_clear_copy(client):
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    var, ver = route["variant_id"], route["version"]
    st = c.get(f"/api/variants/{var}/stops").json()
    assert [(s["kind"], s["order_id"]) for s in st["stops"]] == [("L", "T0"), ("U", "T0"), ("L", "T1"), ("U", "T1")]
    assert st["stops"][0]["place"].startswith("DE 10115") and "Przyjazd" in st["stops"][0]["info"]
    # zmiana kolejności: T1 przed T0 (załadunek i rozładunek razem)
    ver = c.put(f"/api/variants/{var}/stops", json={"version": ver, "order": [2, 3, 0, 1]}).json()["version"]
    assert [s["order_id"] for s in c.get(f"/api/variants/{var}/stops").json()["stops"]] == ["T1", "T1", "T0", "T0"]
    # punkt dodatkowy (geokodowanie z atrapy) na pozycji 1, potem uwaga do niego
    ver = c.post(f"/api/variants/{var}/waypoints", json={"version": ver, "country": "pl", "postal": "00-001", "city": "Warszawa",
                                                         "note": "odbiór kluczy", "position": 1}).json()["version"]
    stops = c.get(f"/api/variants/{var}/stops").json()["stops"]
    assert [s["kind"] for s in stops] == ["L", "W", "U", "L", "U"] and stops[1]["note"] == "odbiór kluczy"
    bad = c.post(f"/api/variants/{var}/waypoints", json={"version": ver, "country": "POL", "postal": ""})
    assert bad.status_code == 400
    ver = c.put(f"/api/variants/{var}/stops", json={"version": ver, "order": [0, 1, 2, 3, 4], "notes": {"1": "nowa uwaga"}}).json()["version"]
    assert c.get(f"/api/variants/{var}/stops").json()["stops"][1]["note"] == "nowa uwaga"
    # usunięcie punktu dodatkowego, potem całego zlecenia przez usunięcie jego załadunku
    ver = c.put(f"/api/variants/{var}/stops", json={"version": ver, "order": [0, 2, 3, 4], "remove": [1]}).json()["version"]
    ver = c.put(f"/api/variants/{var}/stops", json={"version": ver, "order": [1, 2], "remove": [0]}).json()["version"]
    assert [s["order_id"] for s in c.get(f"/api/variants/{var}/stops").json()["stops"]] == ["T0", "T0"]
    assert c.put(f"/api/variants/{var}/stops", json={"version": ver, "order": [9]}).status_code == 400
    # punkty pośrednie: dodanie, przesunięcie, usunięcie
    ver = c.post(f"/api/variants/{var}/vias", json={"version": ver, "action": "add_via", "leg": 0, "lat": 51.0, "lon": 8.0}).json()["version"]
    vias = c.get(f"/api/variants/{var}/map").json()["vias"]
    assert len(vias) == 1 and vias[0]["leg"] == 0
    ver = c.post(f"/api/variants/{var}/vias", json={"version": ver, "action": "move_via", "id": vias[0]["id"], "lat": 50.5, "lon": 7.5}).json()["version"]
    assert c.get(f"/api/variants/{var}/map").json()["vias"][0]["lat"] == 50.5
    ver = c.post(f"/api/variants/{var}/vias", json={"version": ver, "action": "remove_via", "id": 1}).json()["version"]
    assert c.get(f"/api/variants/{var}/map").json()["vias"] == []
    assert c.post(f"/api/variants/{var}/vias", json={"version": ver, "action": "boom"}).status_code == 422
    # dane zlecenia: poprawa kodu odświeża współrzędne i czyści punkty pośrednie, daty i LDM zapisują się
    r = c.patch(f"/api/variants/{var}/orders/T0/data", json={"version": ver, "fields": {"end_postal": "75002", "ldm": 7.5, "unload_date": "2026-12-09", "note": "uwaga"}})
    assert r.status_code == 200
    kid = c.get(f"/api/variants/{var}").json()["children"][0]
    assert kid["LDM"] == 7.5 and kid["Koniec/Rozładunek"] == "09.12.2026"
    ver = r.json()["version"]
    assert c.patch(f"/api/variants/{var}/orders/NIEMA/data", json={"version": ver, "fields": {"ldm": 1}}).status_code == 400
    # kopia do pracy osobistej i wyczyszczenie wariantu
    cp = c.post(f"/api/variants/{var}/copy", json={"to_scope": "personal"}, headers={"X-User": "Ania"})
    assert cp.status_code == 200
    mine = c.get(f"/api/vehicles/{vid}/fleet?scope=personal", headers={"X-User": "Ania"}).json()["routes"]
    assert len(mine) == 1 and len(mine[0]["children"]) == 1
    assert c.post(f"/api/variants/{var}/copy", json={"to_scope": "personal"}).status_code == 400            # bez imienia
    ver = c.post(f"/api/variants/{var}/clear", json={"version": ver}).json()["version"]
    assert c.get(f"/api/variants/{var}").json()["children"] == []


# ---------------------------------------------------------------- eksport do Excela i zapisane widoki
def test_export_xlsx_layout_and_views(client):
    import io
    from openpyxl import load_workbook
    c, store, vid = client
    r = c.get(f"/api/vehicles/{vid}/export.xlsx?scope=group")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "attachment" in r.headers["content-disposition"] and ".xlsx" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Trasy i zlecenia", "Podsumowanie", "Płatne odcinki"]
    ws = wb["Trasy i zlecenia"]
    header = [c_.value for c_ in ws[1]]
    from ltl.route_sheet import COLUMNS
    assert header == COLUMNS and len(header) == 28
    assert ws.cell(row=2, column=1).value.startswith("TR-") and ws.cell(row=3, column=1).value.endswith("-01")
    assert ws.cell(row=2, column=1).font.bold and not ws.cell(row=3, column=1).font.bold          # wiersz trasy pogrubiony
    col = {name: i for i, name in enumerate(header, start=1)}
    assert ws.cell(row=2, column=col["Frachty (€)"]).value == 2500 and ws.cell(row=3, column=col["Frachty (€)"]).value == 1500
    assert ws.cell(row=3, column=col["Start/Załadunek"]).value.year == 2026                         # daty jako prawdziwe daty Excela
    assert ws.freeze_panes == "B2" and ws.auto_filter.ref.startswith("A1:")
    sm = wb["Podsumowanie"]
    assert sm["B1"].value == "WX 1" and any(str(c_.value).startswith("=SUM") for c_ in sm[sm.max_row])
    # widoki tabeli: osobno dla każdego użytkownika, jeden domyślny
    v1 = {"visibility": {"Paliwo (€)": False}, "filters": [{"id": "Skąd", "value": "DE"}], "sorting": [], "pageSize": 50}
    assert c.put("/api/views/Moj%20widok", json={"data": v1, "is_default": True}, headers={"X-User": "Ania"}).status_code == 200
    assert c.put("/api/views/Drugi", json={"data": v1}, headers={"X-User": "Ania"}).status_code == 200
    views = c.get("/api/views", headers={"X-User": "Ania"}).json()
    assert [(v["name"], v["is_default"]) for v in views] == [("Drugi", False), ("Moj widok", True)] and views[1]["data"] == v1
    assert c.get("/api/views", headers={"X-User": "Ewa"}).json() == []
    c.post("/api/views/default", json={"name": "Drugi"}, headers={"X-User": "Ania"})
    assert [v["name"] for v in c.get("/api/views", headers={"X-User": "Ania"}).json() if v["is_default"]] == ["Drugi"]
    c.delete("/api/views/Drugi", headers={"X-User": "Ania"})
    assert [v["name"] for v in c.get("/api/views", headers={"X-User": "Ania"}).json()] == ["Moj widok"]


def test_compare_variants_and_map_error(client):
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    new = c.post(f"/api/routes/{route['route_id']}/variants?scope=group", json={"copy_from": route["variant_id"]}).json()["variant_id"]
    r = c.get(f"/api/routes/{route['route_id']}/compare")
    assert r.status_code == 200
    data = r.json()
    assert data["code"] == route["code"] and [v["variant_id"] for v in data["variants"]] == [route["variant_id"], new]
    assert all(v["cost"] and v["route_info"]["km"] > 0 and v["schedule"] for v in data["variants"])
    assert c.get("/api/routes/99999/compare").status_code == 404
    assert "error" in c.get(f"/api/variants/{route['variant_id']}/map").json()          # powód linii prostej widoczny na mapie


def test_route_start_point_and_departure_date(client):
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    vidv = route["variant_id"]
    st = c.get(f"/api/variants/{vidv}/stops").json()["start"]
    assert st["custom"] is False and "62-800" in st["vehicle"] and st["auto_depart"]            # domyślnie start pojazdu, wyjazd automatyczny
    assert route["row"]["Start/Załadunek"] == st["auto_depart"][8:10] + "." + st["auto_depart"][5:7] + "." + st["auto_depart"][:4]
    r = c.put(f"/api/variants/{vidv}/start", json={"version": route["version"], "country": "de", "postal": "10115", "city": "Berlin",
                                                    "start_at": "2026-12-03T06:00"})
    assert r.status_code == 200
    sheet = c.get(f"/api/variants/{vidv}").json()
    assert sheet["row"]["Start/Załadunek"] == "03.12.2026" and "Berlin" in sheet["row"]["Skąd"] and sheet["start_at"] == "2026-12-03T06:00"
    st = c.get(f"/api/variants/{vidv}/stops").json()["start"]
    assert st["custom"] is True and st["country"] == "DE" and st["place"].startswith("DE 10115") and st["start_at"] == "2026-12-03T06:00"
    assert c.get(f"/api/variants/{vidv}/map").json()["stops"][0]["kind"] == "S"
    # błędne dane i powrót do startu pojazdu
    assert c.put(f"/api/variants/{vidv}/start", json={"version": r.json()["version"], "country": "DEU", "postal": "1"}).status_code == 400
    assert c.put(f"/api/variants/{vidv}/start", json={"version": r.json()["version"], "start_at": "nie-data"}).status_code == 400
    r2 = c.put(f"/api/variants/{vidv}/start", json={"version": r.json()["version"]})
    assert r2.status_code == 200
    st = c.get(f"/api/variants/{vidv}/stops").json()["start"]
    assert st["custom"] is False and st["start_at"] is None
    assert c.post(f"/api/variants/{vidv}/recalc").status_code == 200
    # kolejna trasa podpowiada koniec poprzedniej jako start
    second = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.get(f"/api/variants/{second['variant_id']}/stops").json()["start"]["prev_end"]["country"] == "FR"


def test_plan_with_coordinates_outside_country_is_healed_on_evaluation(client):
    """Zlecenie zapisane z błędnymi współrzędnymi (Dortmund na Antarktydzie) dostaje poprawne z kodu pocztowego przy liczeniu trasy."""
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    v = store.get_variant(route["variant_id"])
    plan = v["data"]
    plan["orders"][0]["start_country"], plan["orders"][0]["start_postal"] = "DE", "44135"
    plan["orders"][0]["start_lat"], plan["orders"][0]["start_lon"] = -78.2, 7.5          # Antarktyda
    store.save_variant(route["variant_id"], plan, by="test", expected_version=v["version"])
    m = c.get(f"/api/variants/{route['variant_id']}/map").json()
    assert all(-5 < s["lat"] < 70 for s in m["stops"]) and all(-5 < p[0] < 70 for leg in m["legs"] for p in leg)


# ------------------------------------------------------------------ Symulator (React): ustawienia, wczytanie, kwalifikacja, ranking
SIM_COORDS = {("DE", "10115"): (52.52, 13.40), ("DE", "04109"): (51.34, 12.37), ("FR", "75001"): (48.86, 2.35),
              ("FR", "77140"): (48.27, 2.70), ("PL", "00-001"): (52.23, 21.01),
              # trzy zlecenia z południa Francji do północnych Niemiec (identyczny ładunek: 2,29 LDM, 4,01 t, 2000 EUR, ta sama data)
              ("FR", "83220"): (43.09, 6.02), ("FR", "13650"): (43.63, 5.52), ("FR", "30870"): (43.83, 4.28),
              ("DE", "22867"): (53.60, 9.82), ("DE", "24576"): (53.87, 9.92), ("DE", "21726"): (53.60, 9.33)}


class FakeGeo:
    """Geokoder bez internetu: kilka znanych kodów, reszta = „środek kraju”."""
    def __init__(self, online=False):
        self.cache_report = {"dropped": 0, "fixed": 0}
        self.db = type("Db", (), {"stats": staticmethod(lambda: {"total": 5, "countries": {"DE": 2, "FR": 2, "PL": 1}, "built": "2026-12-01"})})()

    def prefetch(self, pairs, progress=None):
        return {"missing": 0}

    def locate(self, country, postal, city="", trace=None):
        if trace is not None:
            trace.append(f"sprawdzam {country} {postal}")
        if (country, postal) in SIM_COORDS:
            return (*SIM_COORDS[(country, postal)], "baza")
        return 50.0, 10.0, "kraj"

    def save(self):
        pass

    def set_manual(self, country, postal, lat, lon):
        from ltl.postal import repair
        if repair(country.upper(), lat, lon) is None:
            raise ValueError(f"Współrzędne {lat}, {lon} leżą poza krajem {country.upper()} - sprawdź szerokość i długość.")
        SIM_COORDS[(country.upper(), postal)] = (lat, lon)


def _sim_rows():
    base = {"source": "Timocom", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "OK"}
    return [{**base, "id": "A1", "client": "Alfa", "start_country": "DE", "start_postal": "10115", "end_country": "FR",
             "end_postal": "75001", "ldm": 6.0, "price_eur": 1500, "distance_km": 1050},
            {**base, "id": "B2", "client": "Beta", "start_country": "DE", "start_postal": "04109", "end_country": "FR",
             "end_postal": "77140", "ldm": 5.0, "price_eur": 1200, "distance_km": 950},
            {**base, "id": "C3", "client": "Gamma", "start_country": "DE", "start_postal": "10115", "end_country": "DE",
             "end_postal": "10115", "ldm": 2.0, "price_eur": 300}]


@pytest.fixture
def sim_client(client, monkeypatch):
    from ltl import sim_service
    monkeypatch.setattr(sim_service, "Geocoder", FakeGeo)
    return client


def test_sim_settings_shared_and_personal(sim_client):
    c = sim_client[0]
    s = c.get("/api/sim/settings").json()
    assert s["format"] == "Domyślny" and s["values"]["s_dlevel"] == "Standard" and s["values"]["s_dvar"] == 50.0
    ids = [g["id"] for g in s["groups"]]
    assert ids[0] == "costs" and "tech" in ids and s["groups"][0]["shared"] is True
    r = c.put("/api/sim/settings", json={"values": {"s_fuel": 2.4, "s_speed": 70, "s_dlevel": "Mocny", "s_ncheck": 33}}).json()
    assert r["values"]["s_fuel"] == 2.4 and r["values"]["s_speed"] == 70 and r["values"]["s_dvar"] == 70.0
    assert r["values"]["s_ncheck"] == 40                                  # dokładność zawsze 10 / 20 / 40
    # nowy format: ma własne ustawienia osobiste, ale te same koszty
    c.post("/api/sim/formats", json={"name": "Ania"})
    c.put("/api/sim/settings", json={"format": "Ania", "values": {"s_speed": 60, "s_fuel": 1.1}})
    a, d = c.get("/api/sim/settings?fmt=Ania").json(), c.get("/api/sim/settings").json()
    assert a["values"]["s_speed"] == 60 and d["values"]["s_speed"] == 70
    assert a["values"]["s_fuel"] == d["values"]["s_fuel"] == 1.1          # koszt wspólny: ostatnia zmiana działa wszędzie
    # reguły cen
    rules = d["rules"]
    rules[0]["EUR/LDM"] = 321
    assert c.put("/api/sim/settings", json={"rules": rules}).json()["rules"][0]["EUR/LDM"] == 321
    assert c.get("/api/sim/settings?fmt=Ania").json()["rules"][0]["EUR/LDM"] == 321
    assert c.delete("/api/sim/formats/Ania").json() == {"ok": True}
    assert c.post("/api/sim/formats", json={"name": "  "}).status_code == 400


def test_sim_parse_analyze_search_flow(sim_client):
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    ex = c.get("/api/sim/example").json()["text"]
    p = c.post("/api/sim/parse", json={"text": ex, "keep_history": False}).json()
    assert len(p["orders"]) >= 2 and p["report"][0]["found"] >= 2 and not p["errors"]
    assert c.post("/api/sim/parse", json={"text": "  "}).json()["empty"]
    an = c.post("/api/sim/analyze", json={"orders": _sim_rows(), "online": False}).json()
    sm = an["summary"]
    assert sm["total"] == 3 and sm["used"] == 2 and sm["reasons"][0]["reason"] == "kabotaż (ten sam kraj)"
    by = {o["id"]: o for o in an["orders"]}
    assert by["A1"]["price_kind"] == "oferta" and by["A1"]["exclusion"] == "" and by["A1"]["profit_single_eur"] is not None
    assert c.get("/api/pool").json()["orders"] and {o["id"] for o in c.get("/api/pool").json()["orders"]} == {"A1", "B2"}
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()
    assert res["ltl"]["estimated"] is True                                # „Brak” silnika tras = ranking szacunkowy (linie proste)
    v = res["ltl"]["variants"][0]
    assert v["order_ids"] == [x["order_id"] for x in v["stops"] if x["kind"] == "L"]       # zlecenia wariantu w kolejności załadunków
    assert set(v["order_ids"]) == {"A1", "B2"} and v["profit"] > 0 and v["revenue"] == 2700 and v["clients"] == ["Alfa", "Beta"]
    assert [s["kind"] for s in v["stops"]].count("L") == 2 and res["ftl"]["variants"] == [] and res["n_ftl"] == 0
    m = c.get(f"/api/sim/analysis/{an['analysis_id']}/map", params={"kind": "ltl", "key": v["key"]}).json()
    assert len(m["legs"]) == len(m["stops"]) - 1 and m["stops"][0]["lat"]
    o = c.get(f"/api/sim/analysis/{an['analysis_id']}/orders", params={"ids": "B2,A1"}).json()["orders"]
    assert [x["id"] for x in o] == ["B2", "A1"]
    banned = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "banned": [v["key"]]}).json()
    assert banned["ltl"]["variants"] == []                                # usunięty wariant znika z rankingu
    gone = c.post("/api/sim/search", json={"analysis_id": "nie-ma"})
    assert gone.status_code == 410 and gone.json()["detail"]["code"] == "gone"
    assert c.post("/api/sim/analyze", json={"orders": []}).json()["analysis_id"] is None


def test_sim_estimate_cost_limit_and_pool_follow_the_latest_analysis(sim_client):
    """Cena szacunkowa ponad limit x (paliwo + dni pracy + myto) nie wchodzi do zestawu ani do puli Kalkulatora; pula zawsze odpowiada ostatniej analizie,
    także gdy żadne zlecenie już nie przechodzi (wcześniej zostawały w niej zlecenia sprzed zmiany ustawień)."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False, "s_estratio": 2.0}})
    nopr = {"id": "E1", "source": "Timocom", "client": "Alfa", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "Do negocjacji",
            "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001", "ldm": 8.0, "price_eur": None, "distance_km": 1050}
    an = c.post("/api/sim/analyze", json={"orders": [nopr], "online": False}).json()
    o = an["orders"][0]
    assert o["price_kind"] == "szacunek" and o["exclusion"] == "" and {x["id"] for x in c.get("/api/pool").json()["orders"]} == {"E1"}
    c.put("/api/sim/settings", json={"values": {"s_estratio": 0.5}})                      # szacunek ponad 0,5 x koszt: odpada
    an = c.post("/api/sim/analyze", json={"orders": [nopr], "online": False}).json()
    o = an["orders"][0]
    assert o["price_kind"] == "brak" and "ponad 0,5 x koszt zlecenia" in o["exclusion"] and "paliwo" in o["exclusion"] and "myto" in o["exclusion"]
    assert [r["reason"] for r in an["summary"]["reasons"]] == ["bez ceny"] and an["summary"]["reasons"][0]["count"] == an["summary"]["excluded"]   # „430 km)” nie jest osobnym powodem
    assert an["summary"]["used"] == 0 and c.get("/api/pool").json()["orders"] == []     # pula nie trzyma starego wyniku
    c.put("/api/sim/settings", json={"values": {"s_estratio": 2.0}})
    c.post("/api/sim/analyze", json={"orders": [nopr], "online": False})
    assert {x["id"] for x in c.get("/api/pool").json()["orders"]} == {"E1"}


def test_order_edits_in_the_calculator_are_saved_permanently_in_the_order_lists(sim_client):
    """Zlecenie dodane z listy zleceń (pula Symulatora) i poprawione w Kalkulatorze (cena, zleceniodawca, LDM, waga, dystans, daty, kody) zostaje poprawione
    na stałe także na tej liście: w puli i we wczytanych ofertach Symulatora. Pola tylko Kalkulatora (dyspozytor, płatności) tam nie trafiają,
    a inne zlecenie o tym samym numerze (inne kody) zostaje nietknięte."""
    c, store, vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows()
    store.save_sim_workspace("Domyślny", {"base": rows, "removed": ["X9"], "points": []})
    c.post("/api/sim/analyze", json={"orders": rows, "online": False})
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["A1"]}).status_code == 200
    plan_order = store.get_variant(new["variant_id"])["data"]["orders"][0]
    assert plan_order["pool_fmt"] == "Domyślny"                                          # zlecenie pamięta, z której listy pochodzi
    rev0 = store.get_sim_workspace("Domyślny")["rev"] if store.get_sim_workspace("Domyślny").get("rev") else None
    ver = c.get(f"/api/variants/{new['variant_id']}").json()["version"]

    def pool(oid):
        return next(r for r in c.get("/api/pool").json()["orders"] if r["id"] == oid)

    def base(oid):
        return next(r for r in store.get_sim_workspace("Domyślny")["base"] if r["id"] == oid)
    # pola ze wspólnej listy + pola tylko Kalkulatora
    r = c.patch(f"/api/variants/{new['variant_id']}/orders", json={"version": ver, "format": "Domyślny", "edits": [
        {"order_id": "A1", "client": "Nowy Klient", "price_eur": 1700, "dispatcher": "Ola", "pay_status": "opłacone"}]})
    assert r.status_code == 200 and r.json()["lists"] == {"pool": True, "workspace": True}
    assert pool("A1")["client"] == "Nowy Klient" and pool("A1")["price_used_eur"] == 1700 and pool("A1")["price_eur"] == 1700 and pool("A1")["price_kind"] == "oferta"
    assert base("A1")["client"] == "Nowy Klient" and base("A1")["price_eur"] == 1700
    assert "dispatcher" not in base("A1") and "pay_status" not in base("A1") and pool("A1").get("dispatcher") in (None, "")
    ws = store.get_sim_workspace("Domyślny")
    assert ws["removed"] == ["X9"] and ws["rev"] and ws["rev"] != rev0                    # reszta stanu roboczego bez zmian, nowa wersja zapisu
    assert pool("B2")["price_used_eur"] == 1200 and base("B2")["price_eur"] == 1200       # inne zlecenia nietknięte
    # dane zlecenia: LDM, waga, dystans, daty i kod rozładunku (współrzędne i szacunkowy dystans liczone od nowa)
    r = c.patch(f"/api/variants/{new['variant_id']}/orders/A1/data", json={
        "version": r.json()["version"], "format": "Domyślny",
        "fields": {"ldm": 7.5, "weight_t": 4.5, "distance_km": 1111, "load_date": "2026-12-11", "unload_date": "2026-12-14", "end_postal": "75002"}})
    assert r.status_code == 200 and r.json()["lists"] == {"pool": True, "workspace": True}
    for row in (pool("A1"), base("A1")):
        assert row["ldm"] == 7.5 and row["weight_t"] == 4.5 and row["distance_km"] == 1111 and row["end_postal"] == "75002"
        assert str(row["load_date"])[:10] == "2026-12-11" and str(row["unload_date"])[:10] == "2026-12-14"
    assert pool("A1")["end_lat"] == 52.5 and pool("A1")["distance_est_km"] > 0 and pool("A1")["profit_single_eur"] is not None
    # to samo zlecenie wpisane w trasie z inną treścią (ten sam numer, inne kody) nie rusza listy
    other = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{other['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": [], "manual": [
        {"id": "B2", "client": "Obcy", "start_country": "DE", "start_postal": "99999", "end_country": "FR", "end_postal": "11111", "ldm": 2.0, "weight_t": 1.0, "price_eur": 100}]})
    v2 = c.get(f"/api/variants/{other['variant_id']}").json()
    r = c.patch(f"/api/variants/{other['variant_id']}/orders", json={"version": v2["version"], "format": "Domyślny", "edits": [{"order_id": "B2", "price_eur": 999, "client": "Zmieniony"}]})
    assert r.json()["lists"] == {"pool": False, "workspace": False}
    assert pool("B2")["price_used_eur"] == 1200 and pool("B2")["client"] == "Beta" and base("B2")["client"] == "Beta"
    # starsze zlecenie bez znacznika pochodzenia: lista = bieżący format, o ile numer i kody się zgadzają
    legacy = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{legacy['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["B2"]})
    plan = store.get_variant(legacy["variant_id"])["data"]
    plan["orders"][0]["pool_fmt"] = ""
    store.save_variant(legacy["variant_id"], plan, 2, "t")
    vl = c.get(f"/api/variants/{legacy['variant_id']}").json()
    r = c.patch(f"/api/variants/{legacy['variant_id']}/orders", json={"version": vl["version"], "format": "Domyślny", "edits": [{"order_id": "B2", "price_eur": 1350}]})
    assert r.json()["lists"] == {"pool": True, "workspace": True} and pool("B2")["price_used_eur"] == 1350 and base("B2")["price_eur"] == 1350


CARDS_TEXT = """IT 53021 Abbadia San Salvatore
30.10, 13:00
FR 67100 Strasburg
02.11, 08:00 - 15:00
24 t, mega, standard, firanka, 13,6 ldm
921 km, z naczepą, FTL, monitoring
3 500 PLN
60 dni
29.10.2026
12:51

FR 57800 Cocheren
30.10, 08:00 - 15:00
IT 37017 Fossalta
02.11, 08:00 - 15:00
3 t, firanka, 2,5 ldm
728 km, z naczepą, LTL
-
45 dni
29.10.2026
12:51
"""


def test_exchange_offer_is_read_into_the_add_order_form_and_added_with_all_parameters(client):
    """Oferta skopiowana z giełdy (karta Trans.eu, wiersz Timocom) jest czytana w całości: kody, daty i okna, waga, LDM, km, cena po kursie, typ, opis, termin
    płatności; brakujące rzeczy (zleceniodawca, fracht) są wskazane do dopisania, a zlecenie trafia do trasy ze wszystkimi parametrami."""
    c, store, vid = client
    r = c.post("/api/orders/parse", json={"text": CARDS_TEXT}).json()
    assert r["source"] == "Trans.eu" and len(r["orders"]) == 2
    o, o2 = r["orders"]
    assert (o["start_country"], o["start_postal"], o["start_city"]) == ("IT", "53021", "Abbadia San Salvatore") and (o["end_country"], o["end_postal"]) == ("FR", "67100")
    assert o["load_date"] == "2026-10-30" and o["unload_date"] == "2026-11-02" and o["load_from"] == "2026-10-30T13:00" and o["unload_to"] == "2026-11-02T15:00"
    assert o["weight_t"] == 24.0 and o["ldm"] == 13.6 and o["distance_km"] == 921 and o["load_type"] == "FTL" and o["pay_term_days"] == 60
    assert o["price_cur"] == "PLN" and o["price_orig"] == 3500 and 700 < o["price_eur"] < 900 and "cena z PLN" in o["defaults"][0]       # kwota po bieżącym kursie
    assert "monitoring" in o["description"] and "firanka" in o["description"] and o["missing"] == ["zleceniodawca"]
    assert o2["price_eur"] is None and "fracht" in o2["missing"] and o2["load_type"] == "LTL" and o2["pay_term_days"] == 45
    tc = c.post("/api/orders/parse", json={"text": "FR 77140 Nemours\tGB G1 1 Glasgow\t07.10\t22,00\t13,60\t1176 km\t2500,00 EUR\tOptima Logistics Group S.A."}).json()
    assert tc["source"] == "Timocom" and tc["orders"][0]["client"] == "Optima Logistics Group S.A." and tc["orders"][0]["price_eur"] == 2500
    assert c.post("/api/orders/parse", json={"text": "zwykły tekst, żadnej oferty"}).json() == {"orders": [], "source": ""}
    assert c.post("/api/orders/parse", json={"text": "x" * 200_001}).status_code == 422                         # limit rozmiaru tekstu
    # dodanie do trasy: sparsowane pola + to, co dopisał użytkownik (zleceniodawca, fracht, uwaga); numeru z giełdy nie przenosimy (powstaje M1)
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    keep = ("source", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date", "load_from", "load_to",
            "unload_from", "unload_to", "weight_t", "ldm", "distance_km", "load_type", "description", "pay_term_days")
    manual = {**{k: o[k] for k in keep}, "client": "Moja Spedycja", "price_eur": 2100, "note": "Rampa 3"}
    assert c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": [], "manual": [manual]}).status_code == 200
    po = store.get_variant(new["variant_id"])["data"]["orders"][0]
    assert po["id"] == "M1" and po["client"] == "Moja Spedycja" and po["price_eur"] == 2100 and po["note"] == "Rampa 3" and po["source"] == "Trans.eu"
    assert po["distance_km"] == 921 and po["load_type"] == "FTL" and po["pay_term_days"] == 60 and po["load_from"].startswith("2026-10-30T13:00")
    assert po["start_lat"] is not None and "monitoring" in po["description"]
    kid = c.get(f"/api/variants/{new['variant_id']}").json()["children"][0]
    assert kid["Termin płatności"] == "60 dni" and kid["Zleceniodawca"] == "Moja Spedycja" and kid["Frachty (€)"] == 2100


def test_sim_workspace_persists_per_format_and_tables(sim_client):
    c = sim_client[0]
    assert c.get("/api/sim/workspace").json() == {}                           # nic jeszcze nie wczytano
    ws = {"base": _sim_rows(), "removed": ["B2"], "banned": ["A1+B2"], "sources": [{"name": "Wklejony tekst", "text": "x"}], "fx": {"pln": 4.25}}
    rev = c.put("/api/sim/workspace", json={"data": ws}).json()["rev"]
    got = c.get("/api/sim/workspace").json()
    assert got["rev"] == rev and got["removed"] == ["B2"] and len(got["base"]) == 3          # widać w każdej karcie i na każdym urządzeniu
    c.post("/api/sim/formats", json={"name": "Ania"})
    assert c.get("/api/sim/workspace?fmt=Ania").json() == {}                  # inny format = osobny stan roboczy
    assert c.put("/api/sim/workspace", json={"data": ws}).json()["rev"] != rev                # każdy zapis = nowa wersja
    c.delete("/api/sim/workspace")
    assert c.get("/api/sim/workspace").json() == {}
    # zapisane tabele zleceń
    assert c.get("/api/sim/tables").json()["tables"] == []
    saved = c.post("/api/sim/tables", json={"name": "Tydzień 42", "orders": _sim_rows()}).json()
    assert saved["name"] == "Tydzień 42" and saved["tables"][0]["n_rows"] == 3
    dup = c.post("/api/sim/tables", json={"name": "Tydzień 42", "orders": _sim_rows()})
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "exists"
    assert c.post("/api/sim/tables", json={"name": "Tydzień 42", "orders": _sim_rows()[:2], "overwrite": True}).json()["tables"][0]["n_rows"] == 2
    assert c.post("/api/sim/tables", json={"name": " ", "orders": _sim_rows()}).status_code == 400
    assert [o["id"] for o in c.get("/api/sim/tables/Tydzień 42").json()["orders"]] == ["A1", "B2"]
    assert c.get("/api/sim/tables/brak").status_code == 404
    assert c.delete("/api/sim/tables/Tydzień 42").json()["tables"] == []


def test_sim_history_geo_reparse_points_and_ghosts(sim_client, monkeypatch):
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    ex = c.get("/api/sim/example").json()["text"]
    p = c.post("/api/sim/parse", json={"text": ex, "keep_history": True}).json()
    assert p["reparsable"] and p["sources"][0]["text"] == ex and p["fx"]["gbp"] == 1.16
    # zmiana kursu GBP -> ponowne wczytanie ze źródeł daje inną cenę w EUR
    gb = lambda d: [o for o in d["orders"] if "GBP" in (o["defaults_used"] or "")]
    c.put("/api/sim/settings", json={"values": {"s_gbp": 1.5}})
    again = c.post("/api/sim/parse", json={"sources": p["sources"], "text": "", "keep_history": False}).json()
    assert len(again["orders"]) == len(p["orders"])
    # historia: filtry, statystyki i edycja ceny zrealizowanej
    h = c.post("/api/sim/history", json={}).json()
    assert h["total"] >= 2 and h["stats"]["count"] == len(h["rows"]) and h["outcomes"] == ["zrealizowane", "przegrane", "nieaktualne"]
    only = c.post("/api/sim/history", json={"from_countries": [h["rows"][0]["start_country"]], "limit": 1}).json()
    assert len(only["rows"]) == 1
    rid = h["rows"][0]["id"]
    assert c.patch("/api/sim/history", json={"changes": [{"id": rid, "realized_price_eur": 777, "outcome": "zrealizowane", "note": "ok"}]}).json()["updated"] == 1
    assert [r for r in c.post("/api/sim/history", json={"outcome": "zrealizowane"}).json()["rows"]][0]["realized_price_eur"] == 777
    # współrzędne ręczne: poprawne i spoza kraju
    r = c.post("/api/sim/geo/manual", json={"codes": [{"country": "DE", "postal": "99999", "lat": 52.5, "lon": 13.4},
                                                       {"country": "DE", "postal": "88888", "lat": -33.0, "lon": 151.0}]}).json()
    assert r["saved"] == 1 and "poza krajem" in r["errors"][0]
    # punkty dodatkowe i własny ładunek jadą w każdym wariancie; trasy pozostałych wariantów jako szare linie
    an = c.post("/api/sim/analyze", json={"orders": _sim_rows(), "online": False}).json()
    pts = [{"country": "PL", "postal": "00-001", "desc": "magazyn"},
           {"country": "DE", "postal": "10115", "desc": "własny", "ldm": 2.0, "weight": 1.0, "price": 100, "drop_country": "FR", "drop_postal": "75001"}]
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "points": pts}).json()
    assert res["forced"] and res["own_orders"][0]["id"] == res["forced"][0]
    assert all(res["forced"][0] in v["order_ids"] for v in res["ltl"]["variants"]) and res["ltl"]["variants"]
    assert any(s["kind"] == "W" for s in res["ltl"]["variants"][0]["stops"])
    assert {o["id"] for o in c.get("/api/pool").json()["orders"]} >= {"A1", "B2", res["forced"][0]}
    plain = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()
    keys = [v["key"] for v in plain["ltl"]["variants"]]
    g = c.get(f"/api/sim/analysis/{an['analysis_id']}/ghosts", params={"kind": "ltl", "key": keys[0]}).json()["ghosts"]
    assert all(x["rank"] != 1 and len(x["shape"]) >= 2 and len(x["at"]) == 2 for x in g) and len(g) == len(keys) - 1


def test_sim_accounts_isolation_limits_and_hostile_input(sim_client, monkeypatch):
    """Stan roboczy Symulatora jest osobisty; dane z przeglądarki są niezaufane (limity, dziwne wartości, powtórzone numery)."""
    from ltl.accounts import Accounts
    Accounts.reset_locks()
    c, store, _ = sim_client
    monkeypatch.setenv("APP_PASSWORD", "serwer-1")
    c.post("/api/setup", json={"setup_password": "serwer-1", "username": "adm", "display_name": "Admin", "password": "haslo1234"})
    c.post("/api/users", json={"username": "ania", "display_name": "Ania", "password": "haslo5678"})
    c.post("/api/users", json={"username": "jan", "display_name": "Jan", "password": "haslo5678"})
    # Ania zapisuje swoje oferty; Jan nie widzi ich ani nie nadpisze, nawet podając jej format
    c.post("/api/logout")
    c.post("/api/login", json={"username": "ania", "password": "haslo5678"})
    c.put("/api/sim/workspace", json={"data": {"base": _sim_rows()}})
    assert len(c.get("/api/sim/workspace").json()["base"]) == 3
    c.post("/api/logout")
    c.post("/api/login", json={"username": "jan", "password": "haslo5678"})
    assert c.get("/api/sim/workspace?fmt=Ania").json() == {}                  # własny format Jana, nie Ani
    c.put("/api/sim/workspace", json={"format": "Ania", "data": {"base": []}})
    assert store.get_sim_workspace("Jan")["base"] == [] and len(store.get_sim_workspace("Ania")["base"]) == 3
    # cudzego formatu nie usunie zwykły użytkownik
    assert c.delete("/api/sim/formats/Ania").status_code == 403 and "Ania" in store.list_formats()
    assert c.delete("/api/sim/formats/Jan").status_code == 400                # ani własnego (konto go używa)
    # limity rozmiaru
    assert c.post("/api/sim/parse", json={"text": "x", "files": [{"name": f"{i}.txt", "data": ""} for i in range(11)]}).status_code == 422
    assert c.post("/api/sim/analyze", json={"orders": [{}] * 20001}).status_code == 422
    assert c.post("/api/sim/history", json={"limit": 10 ** 9}).status_code == 422
    big = c.post("/api/sim/parse", content=b'{"text": "' + b"a" * (26 * 1024 * 1024) + b'"}', headers={"Content-Type": "application/json"})
    assert big.status_code == 413 and big.json()["detail"]["code"] == "too_large"
    # wrogie wartości: nie psują analizy ani wyszukiwania
    bad = [{**_sim_rows()[0], "ldm": -5, "weight_t": 1e9, "price_eur": 1e308, "distance_km": -1},
           {**_sim_rows()[0]}, {**_sim_rows()[1], "id": "A1"}, {"id": None, "start_country": 5}]
    an = c.post("/api/sim/analyze", json={"orders": bad, "online": False}).json()
    ids = [o["id"] for o in an["orders"]]
    assert len(ids) == len(set(ids)) == 3 and all(0 <= o["ldm"] <= 100 and o["weight_t"] <= 200 for o in an["orders"])    # unikalne numery, liczby w granicach
    assert c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).status_code == 200


def test_security_headers_on_api_responses(client):
    r = client[0].get("/api/session")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "SAMEORIGIN" and r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    # kafelki OpenStreetMap blokują żądania bez Referera: polityka nie może go wyłączać
    assert r.headers["referrer-policy"] not in ("no-referrer", "same-origin", "origin-when-cross-origin-never")


def test_sim_bodies_default_and_explicit_empty(sim_client):
    from ltl.eligibility import DEFAULT_BODIES
    c = sim_client[0]
    assert c.get("/api/sim/settings").json()["values"]["s_bodies"] == list(DEFAULT_BODIES)     # format bez ustawienia: domyślne nadwozia
    assert c.put("/api/sim/settings", json={"values": {"s_bodies": []}}).json()["values"]["s_bodies"] == []   # świadomie puste zostaje puste
    assert c.get("/api/sim/settings").json()["values"]["s_bodies"] == []


def test_sim_incomplete_rule_rows_are_kept_in_editor_but_ignored_in_calculations(sim_client):
    from ltl.sim_service import build_params
    c, store, _ = sim_client
    rules = c.get("/api/sim/settings").json()["rules"]
    cols = c.get("/api/sim/settings").json()["rule_columns"]
    empty = {cols[0]: True, cols[1]: "", cols[2]: "z kraju", cols[3]: "", cols[4]: 0, cols[5]: 0, cols[6]: ""}
    saved = c.put("/api/sim/settings", json={"rules": rules + [empty]}).json()["rules"]
    assert len(saved) == len(rules) + 1                                        # nowy, jeszcze pusty wiersz nie znika z edytora
    from ltl.sim_service import SimService
    p = SimService(store).params(None)
    assert len(p.rules) == len([r for r in rules if r[cols[3]] and r[cols[4]]])        # a obliczenia go pomijają


def test_sim_transeu_url_template_is_admin_only_and_http_only(sim_client):
    from ltl.sim_service import SimService
    c, store, _ = sim_client
    tpl = "https://platform.example/freights?lc={from_country}&lp={from_postal}&uc={to_country}&up={to_postal}"
    assert c.put("/api/sim/settings", json={"values": {"s_transeu_url": tpl}}).json()["values"]["s_transeu_url"] == tpl
    assert any(f["key"] == "s_transeu_url" and f["kind"] == "text" for g in c.get("/api/sim/settings").json()["groups"] for f in g["fields"])
    bad = c.put("/api/sim/settings", json={"values": {"s_transeu_url": "javascript:alert(1)"}}).json()["values"]["s_transeu_url"]
    assert bad == ""                                                          # niedozwolony adres (nie http/https) jest odrzucony
    c.put("/api/sim/settings", json={"values": {"s_transeu_url": tpl}})
    svc = SimService(store)
    assert svc.save_settings(None, {"s_transeu_url": "https://zly.example/"}, admin=False)["values"]["s_transeu_url"] == tpl      # zwykłe konto nie zmienia
    assert svc.save_settings(None, {"s_transeu_url": ""}, admin=True)["values"]["s_transeu_url"] == ""
    assert not any(g["id"] == "tech" for g in svc.settings_state(None, admin=False)["groups"])                                   # i nie widzi pola


# ------------------------------------------------------------------ Kalkulator: przeciąganie (przenoszenie zleceń, kolejność tras), cofanie
def _two_routes(c, vid):
    r2 = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    routes = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    return routes[0], next(r for r in routes if r["route_id"] == r2["route_id"])


def test_move_order_between_routes_atomic_and_versioned(client):
    c, store, vid = client
    a, b = _two_routes(c, vid)
    assert [k["order_id"] for k in a["children"]] == ["T0", "T1"] and b["children"] == []
    r = c.post(f"/api/variants/{a['variant_id']}/orders/T1/move?scope=group",
               json={"to_variant": b["variant_id"], "version": a["version"], "to_version": b["version"]})
    assert r.status_code == 200
    fa = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert [k["order_id"] for k in fa[0]["children"]] == ["T0"] and [k["order_id"] for k in fa[1]["children"]] == ["T1"]
    assert fa[0]["version"] == r.json()["version"] and fa[1]["version"] == r.json()["to_version"]
    # stare wersje = konflikt (ktoś zmienił trasę): nic się nie zapisuje
    stale = c.post(f"/api/variants/{fa[0]['variant_id']}/orders/T0/move?scope=group",
                   json={"to_variant": fa[1]["variant_id"], "version": a["version"], "to_version": fa[1]["version"]})
    assert stale.status_code == 409 and stale.json()["code"] == "conflict"
    again = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert [k["order_id"] for k in again[0]["children"]] == ["T0"] and [k["order_id"] for k in again[1]["children"]] == ["T1"]
    assert r.json()["at"] == {"order": 1, "stop": 2}                          # dawne miejsce T1 w źródle (do „Cofnij”)
    # „Cofnij” z miejscem: T1 wraca dokładnie tam, gdzie był (a nie na koniec), także w kolejności punktów
    back = c.post(f"/api/variants/{again[1]['variant_id']}/orders/T1/move?scope=group",
                  json={"to_variant": again[0]["variant_id"], "version": again[1]["version"], "to_version": again[0]["version"], "at": {"order": 0, "stop": 0}})
    assert back.status_code == 200
    restored = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert [k["order_id"] for k in restored[0]["children"]] == ["T1", "T0"] and restored[1]["children"] == []
    again = c.post(f"/api/variants/{restored[0]['variant_id']}/orders/T1/move?scope=group",
                   json={"to_variant": restored[1]["variant_id"], "version": restored[0]["version"], "to_version": restored[1]["version"]}).json()
    again = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    # to samo zlecenie na tę samą trasę albo zlecenie, którego tam nie ma, są odrzucone
    same = c.post(f"/api/variants/{again[0]['variant_id']}/orders/T0/move?scope=group",
                  json={"to_variant": again[0]["variant_id"], "version": again[0]["version"], "to_version": again[0]["version"]})
    assert same.status_code == 409 and same.json()["detail"]["code"] == "move"
    nope = c.post(f"/api/variants/{again[0]['variant_id']}/orders/ZZ/move?scope=group",
                  json={"to_variant": again[1]["variant_id"], "version": again[0]["version"], "to_version": again[1]["version"]})
    assert nope.status_code == 409 and "nie ma" in nope.json()["detail"]["message"]


def test_remove_returns_order_for_undo_and_reorder_route(client):
    c, store, vid = client
    a, b = _two_routes(c, vid)
    r = c.delete(f"/api/variants/{a['variant_id']}/orders/T1?version={a['version']}&scope=group").json()
    assert r["removed"]["id"] == "T1" and r["removed"]["price_eur"] == 1000
    # „Cofnij”: to samo zlecenie wraca z oryginalnymi danymi (cena, współrzędne) przez ``manual``
    back = c.post(f"/api/variants/{a['variant_id']}/orders?scope=group", json={"version": r["version"], "manual": [r["removed"]]})
    assert back.status_code == 200
    kids = c.get(f"/api/variants/{a['variant_id']}").json()["children"]
    assert [k["order_id"] for k in kids] == ["T0", "T1"] and kids[1]["Frachty (€)"] == 1000
    # kolejność tras: przeniesienie na wskazane miejsce
    first = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert [x["route_id"] for x in first] == [a["route_id"], b["route_id"]]
    assert c.post(f"/api/routes/{b['route_id']}/reorder", json={"index": 0}).status_code == 200
    second = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert [x["route_id"] for x in second] == [b["route_id"], a["route_id"]]
    assert c.post(f"/api/routes/{b['route_id']}/reorder", json={"index": 99}).status_code == 200      # poza zakresem = na koniec
    assert [x["route_id"] for x in c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]] == [a["route_id"], b["route_id"]]
    assert c.post(f"/api/routes/{b['route_id']}/reorder", json={"index": -1}).status_code == 422


def test_send_variant_keeps_stop_sequence_and_sheet_days_match_paid_days(client):
    """Wariant z Symulatora (załadunek A, B, rozładunek B, A) trafia do Kalkulatora w tej samej kolejności; „Dni trasy” nie są mniejsze niż dni w kosztach."""
    import math

    import pandas as pd
    from ltl import runtime, settings
    from ltl.costs import operating_cost
    c, store, vid = client
    rows = [{"id": i, "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
             "start_lat": 53.5, "start_lon": 10.0 + d, "end_lat": 48.8, "end_lon": 2.3 + d, "ldm": 3.0, "weight_t": 4.0, "price_eur": 800.0}
            for i, d in (("Z1", 0.0), ("Z2", 0.3))]
    store.save_pool("Domyślny", pd.DataFrame(rows))
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    stops = [{"kind": "L", "order_id": "Z1"}, {"kind": "L", "order_id": "Z2"}, {"kind": "U", "order_id": "Z2"}, {"kind": "U", "order_id": "Z1"}]
    r = c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["Z1", "Z2"], "stops": stops})
    assert r.status_code == 200
    got = c.get(f"/api/variants/{new['variant_id']}/stops").json()["stops"]
    assert [(s["kind"], s["order_id"]) for s in got] == [(s["kind"], s["order_id"]) for s in stops]
    sheet = c.get(f"/api/variants/{new['variant_id']}").json()["row"]
    paid_days = operating_cost(sheet["Km"], 4, runtime.cost_params(settings.sanitize({})))["days"]          # koszty trasy liczą się z ustawień (zasady czasu pracy)
    assert sheet["Dni trasy"] >= paid_days
    assert abs(sheet["Koszt dzienny (€)"] - sheet["Koszt razem (€)"] / sheet["Dni trasy"]) < 0.02      # koszt dzienny = koszt / dni pokazane w arkuszu
    # kolejność w prośbie (np. załadunków wariantu) to też kolejność zleceń na trasie: numery -01, -02 idą za nią, nie za kolejnością w puli
    rev = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{rev['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["Z2", "Z1"]})
    assert [k["order_id"] for k in c.get(f"/api/variants/{rev['variant_id']}").json()["children"]] == ["Z2", "Z1"]
    # bez kolejności zlecenia jadą po kolei
    other = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{other['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["Z1", "Z2"]})
    got = c.get(f"/api/variants/{other['variant_id']}/stops").json()["stops"]
    assert [(s["kind"], s["order_id"]) for s in got] == [("L", "Z1"), ("U", "Z1"), ("L", "Z2"), ("U", "Z2")]


def test_send_variant_with_start_point_sets_the_same_own_start_and_departure(client):
    """Wariant z Symulatora z ustalonym punktem początkowym: nowa trasa ma ten sam własny start (a nie koniec poprzedniej trasy ani bazę auta)
    i ręczną datę wyjazdu; błędny punkt albo data = 400 bez zmian w trasie."""
    import pandas as pd
    c, store, vid = client
    store.save_pool("Domyślny", pd.DataFrame([{"id": "S1", "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR",
                                              "end_postal": "75001", "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3,
                                              "ldm": 3.0, "weight_t": 4.0, "price_eur": 800.0}]))
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    path = f"/api/variants/{new['variant_id']}/orders?scope=group"
    bad = c.post(path, json={"version": 1, "order_ids": ["S1"], "start": {"country": "POL", "postal": "62-800"}})
    assert bad.status_code == 400 and c.get(f"/api/variants/{new['variant_id']}").json()["children"] == []
    bad = c.post(path, json={"version": 1, "order_ids": ["S1"], "start": {"country": "PL", "postal": "62-800"}, "start_at": "nie-data"})
    assert bad.status_code == 400 and c.get(f"/api/variants/{new['variant_id']}").json()["children"] == []
    ok = c.post(path, json={"version": 1, "order_ids": ["S1"], "start": {"country": "pl", "postal": "62-800", "city": "Kalisz"}, "start_at": "2026-12-03T06:00"})
    assert ok.status_code == 200
    sheet = c.get(f"/api/variants/{new['variant_id']}").json()
    assert sheet["start"]["source"] == "own" and sheet["row"]["Skąd"] == "PL · Kalisz" and sheet["row"]["Start/Załadunek"] == "03.12.2026"
    st = c.get(f"/api/variants/{new['variant_id']}/stops").json()["start"]
    assert st["source"] == "own" and st["country"] == "PL" and st["postal"] == "62-800" and st["start_at"] == "2026-12-03T06:00"
    # bez punktu początkowego trasa dostaje start automatyczny (baza auta - to pierwsza trasa), a data nie jest zapisywana
    other = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{other['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["S1"], "start_at": "2026-12-03T06:00"})
    st = c.get(f"/api/variants/{other['variant_id']}/stops").json()["start"]
    assert st["source"] in ("prev", "vehicle") and st["start_at"] is None


def test_vehicle_capacity_change_refreshes_cached_sheet_warnings(client):
    """Arkusz trasy jest w pamięci podręcznej; zmiana pojemności auta (LDM, tonaż) musi od razu zmienić ostrzeżenia o przeładowaniu."""
    c, store, vid = client
    first = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    assert first["problems"] == []                                      # 5 LDM / 8 t na raz, limit 13,6 LDM / 24 t
    v = next(x for x in c.get("/api/vehicles?scope=group").json() if x["id"] == vid)
    r = c.put(f"/api/vehicles/{vid}", json={"name": v["name"], "start_country": v["start_country"], "start_postal": v["start_postal"],
                                            "start_city": v["start_city"], "max_ldm": 4.0, "max_weight_t": 6.0})
    assert r.status_code == 200
    now = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    assert any("LDM" in p for p in now["problems"]) and any(" t" in p for p in now["problems"])
    assert now["limits"] == {"max_ldm": 4.0, "max_weight_t": 6.0}
    c.put(f"/api/vehicles/{vid}", json={"name": v["name"], "start_country": v["start_country"], "start_postal": v["start_postal"],
                                        "start_city": v["start_city"], "max_ldm": 13.6, "max_weight_t": 24.0})
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]["problems"] == []


def test_next_route_starts_where_previous_ended_unless_own_or_base_start(client):
    """Kolejna trasa auta liczy się od końca poprzedniej (tam auto stoi), nie od bazy; własny start i „start z bazy” to świadome wyjątki."""
    import pandas as pd
    from ltl.geo import haversine_km
    c, store, vid = client
    store.save_pool("Domyślny", pd.DataFrame([{"id": "P1", "client": "N", "start_country": "FR", "start_postal": "75001", "end_country": "FR",
                                              "end_postal": "69001", "start_lat": 48.86, "start_lon": 2.35, "end_lat": 45.76, "end_lon": 4.84,
                                              "ldm": 3.0, "weight_t": 4.0, "price_eur": 700.0}]))
    c.post(f"/api/vehicles/{vid}/routes?scope=group")                                      # trasa 2: pusta (jej nie liczymy jako poprzedniej)
    third = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.post(f"/api/variants/{third['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["P1"]}).status_code == 200
    leg = float(haversine_km(48.86, 2.35, 45.76, 4.84)) * 1.2                              # Paryż -> Lyon
    to_paris = float(haversine_km(52.5, 13.4, 48.86, 2.35)) * 1.2                          # baza auta (atrapa geokodera) -> Paryż

    def sheet():
        return c.get(f"/api/variants/{third['variant_id']}").json()

    first = sheet()
    assert abs(first["row"]["Km"] - leg) < 3 and first["row"]["Skąd"].startswith("FR")                # od końca trasy 1, mimo pustej trasy 2
    assert first["start"]["source"] == "prev" and first["start"]["place"].startswith("FR")             # arkusz mówi, skąd startuje trasa
    assert first["assumptions"]["day_cost_eur"] == 300 and first["assumptions"]["fuel_eur_l"] == 1.7 and first["assumptions"]["windows"] is True
    stops = c.get(f"/api/variants/{third['variant_id']}/stops").json()["start"]
    assert stops["source"] == "prev" and stops["prev_end"]["country"] == "FR" and stops["base"] is False
    m = c.get(f"/api/variants/{third['variant_id']}/map").json()["stops"][0]
    assert m["kind"] == "S" and abs(m["lat"] - 48.86) < 0.01                                       # mapa startuje tam samo co koszty
    assert c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][-1]["row"]["Km"] == first["row"]["Km"]   # lista tras = arkusz pojedynczy
    # start z bazy auta: dojazd z bazy wraca do kosztów, „Skąd” pokazuje bazę
    ver = sheet()["version"]
    assert c.put(f"/api/variants/{third['variant_id']}/start", json={"version": ver, "base": True}).status_code == 200
    based = sheet()
    assert abs(based["row"]["Km"] - (leg + to_paris)) < 3 and based["row"]["Skąd"] == "PL · Kalisz" and based["start"]["source"] == "vehicle"
    st = c.get(f"/api/variants/{third['variant_id']}/stops").json()["start"]
    assert st["source"] == "vehicle" and st["base"] is True
    # zapis samej daty wyjazdu zachowuje wybór bazy; powrót do startu automatycznego wraca do końca poprzedniej trasy
    assert c.put(f"/api/variants/{third['variant_id']}/start", json={"version": based["version"], "base": True, "start_at": "2026-12-20T06:00"}).status_code == 200
    assert c.get(f"/api/variants/{third['variant_id']}/stops").json()["start"]["base"] is True
    ver = sheet()["version"]
    assert c.put(f"/api/variants/{third['variant_id']}/start", json={"version": ver}).status_code == 200
    back = sheet()
    assert abs(back["row"]["Km"] - leg) < 3 and c.get(f"/api/variants/{third['variant_id']}/stops").json()["start"]["source"] == "prev"
    # własny punkt startowy wygrywa z końcem poprzedniej trasy
    assert c.put(f"/api/variants/{third['variant_id']}/start", json={"version": back["version"], "country": "DE", "postal": "10115", "city": "Berlin"}).status_code == 200
    own = sheet()
    assert own["row"]["Skąd"] == "DE · Berlin" and own["row"]["Km"] > leg + 500 and own["start"]["source"] == "own"
    assert c.get(f"/api/variants/{third['variant_id']}/stops").json()["start"]["source"] == "own"
    # zmiana końca trasy 1 zmienia start (i koszt) trasy 3 - arkusz w pamięci podręcznej nie może zostać stary
    ver = sheet()["version"]
    assert c.put(f"/api/variants/{third['variant_id']}/start", json={"version": ver}).status_code == 200          # start automatyczny
    before = sheet()["row"]["Km"]
    r1 = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    assert c.patch(f"/api/variants/{r1['variant_id']}/orders/T1/data",
                   json={"version": r1["version"], "fields": {"end_country": "DE", "end_postal": "10115"}}).status_code == 200   # atrapa: (52,5; 13,4)
    assert sheet()["row"]["Km"] > before + 500
    # pierwsza trasa nie ma poprzedniej: zawsze start pojazdu
    assert c.get(f"/api/variants/{r1['variant_id']}/stops").json()["start"]["source"] == "vehicle"


def test_fleet_parallel_matches_sequential_reference(client):
    """Zimna lista tras auta liczy trasy równolegle, ale wynik (start z końca poprzedniej, trasa pusta, własny start, start z bazy, wybrane warianty)
    jest identyczny z dawnym liczeniem po kolei (``tests/ref_fleet.py``); a trasy naprawdę liczą się naraz."""
    import threading
    import time
    import pandas as pd
    from ref_fleet import fleet_sequential
    c, store, vid = client
    pool = [{"id": f"Q{i}", "client": "N", "start_country": "FR", "start_postal": "75001", "end_country": "FR", "end_postal": "69001",
             "start_lat": 48.86, "start_lon": 2.35 + i * 0.01, "end_lat": 45.76, "end_lon": 4.84 + i * 0.01, "ldm": 3.0, "weight_t": 4.0,
             "price_eur": 700.0 + i, "load_date": f"2026-12-{10 + 3 * i:02d}", "unload_date": f"2026-12-{11 + 3 * i:02d}"} for i in range(5)]
    store.save_pool("Domyślny", pd.DataFrame(pool))
    made = []
    for i in range(6):                                                           # trasy 2..7: zlecenie, pusta, zlecenie, własny start, baza, zlecenie
        r = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
        made.append(r)
    for r, oid in ((made[0], "Q0"), (made[2], "Q1"), (made[3], "Q2"), (made[4], "Q3"), (made[5], "Q4")):
        assert c.post(f"/api/variants/{r['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": [oid]}).status_code == 200
    v3 = c.get(f"/api/variants/{made[3]['variant_id']}").json()["version"]
    assert c.put(f"/api/variants/{made[3]['variant_id']}/start", json={"version": v3, "country": "DE", "postal": "10115", "city": "Berlin"}).status_code == 200
    v4 = c.get(f"/api/variants/{made[4]['variant_id']}").json()["version"]
    assert c.put(f"/api/variants/{made[4]['variant_id']}/start", json={"version": v4, "base": True}).status_code == 200

    svc = api_app.service()
    ctx, vehicle = svc.ctx(None), svc.vehicle(vid)
    calls, live, peak = [], [0], [0]
    lock = threading.Lock()
    inner = ctx.get_route

    def slow(v, vias):                                                           # każda trasa „czeka na serwer” - sprawdzamy, że czekają naraz
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
            calls.append(1)
        time.sleep(0.05)
        try:
            return inner(v, vias)
        finally:
            with lock:
                live[0] -= 1
    ctx.get_route = slow
    svc.recalc()
    t0 = time.time()
    fast = svc.fleet(ctx, vehicle, "group", "")
    elapsed = time.time() - t0
    svc.recalc()
    slow_ref = fleet_sequential(svc, ctx, vehicle, "group", "")
    assert len(fast) == len(slow_ref) == 7 and [x["variant_id"] for x in fast] == [x["variant_id"] for x in slow_ref]
    assert fast == slow_ref
    assert peak[0] >= 2 and elapsed < 0.05 * len(calls) / 1.5                    # liczone naraz, nie po kolei
    assert [x["start"]["source"] for x in fast if x["start"]] == ["vehicle", "prev", "prev", "own", "vehicle", "prev"]
    assert svc.fleet(ctx, vehicle, "group", "") == fast                            # ciepła lista = ta sama
    sel = {made[0]["route_id"]: made[0]["variant_id"]}                                   # wybrane warianty też tak samo
    assert svc.fleet(ctx, vehicle, "group", "", sel) == fleet_sequential(svc, ctx, vehicle, "group", "", sel)


def test_sim_foreign_prices_follow_exchange_rate_automatically(sim_client):
    """Zmiana kursu waluty przelicza ceny wczytanych ofert przy kolejnej analizie (bez ponownego wczytania); cena poprawiona ręcznie zostaje."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_pln": 4.25}})
    text = ("DE 20095 Hamburg\tFR 75001 Paris\t10.12\t5,00\t3,50\t1050 km\t4 250 PLN\tFirma X\n"
            "DE 10115 Berlin\tFR 77140 Nemours\t10.12\t5,00\t3,50\t950 km\t1 200 EUR\tFirma Y\n")
    rows = c.post("/api/sim/parse", json={"text": text, "keep_history": False}).json()["orders"]
    pln_row = next(r for r in rows if r["price_cur"] == "PLN")
    assert pln_row["price_orig"] == 4250 and pln_row["price_eur"] == 1000.0

    def prices(an):
        return {o["id"]: o["price_eur"] for o in an["orders"]}
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    assert prices(an)[pln_row["id"]] == 1000.0 and an["repriced"] == [] and an["summary"]["repriced"] == 0
    c.put("/api/sim/settings", json={"values": {"s_pln": 5.0}})                       # kurs się zmienił, rows z przeglądarki są stare
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    assert prices(an)[pln_row["id"]] == 850.0 and an["summary"]["repriced"] == 1 and an["summary"]["fx_legacy"] == 0
    [fix] = an["repriced"]
    assert fix["id"] == pln_row["id"] and fix["price_eur"] == 850.0 and fix["price_auto"] == 850.0 and "4 250 → 850 EUR" in fix["defaults_used"]
    pool = {o["id"]: o for o in c.get("/api/pool").json()["orders"]}
    assert pool[pln_row["id"]]["price_eur"] == 850.0                                    # Kalkulator dostaje cenę po bieżącym kursie
    # front zapisał poprawki do tabeli wczytanych ofert: kolejna analiza nic już nie zmienia
    synced = [{**r, **(fix if r["id"] == fix["id"] else {})} for r in rows]
    again = c.post("/api/sim/analyze", json={"orders": synced, "online": False}).json()
    assert prices(again)[pln_row["id"]] == 850.0 and again["summary"]["repriced"] == 0
    # cena wpisana ręcznie nie jest ruszana przez kurs
    hand = [{**r, "price_eur": 999.0} if r["id"] == pln_row["id"] else r for r in rows]
    c.put("/api/sim/settings", json={"values": {"s_pln": 4.0}})
    an = c.post("/api/sim/analyze", json={"orders": hand, "online": False}).json()
    assert prices(an)[pln_row["id"]] == 999.0 and an["summary"]["repriced"] == 0
    # tabela wczytana dawniej (bez zapamiętanej kwoty): ceny bez zmian, ale wiemy o takich ofertach
    legacy = [{k: v for k, v in r.items() if not k.startswith("price_") or k == "price_eur"} for r in rows]
    an = c.post("/api/sim/analyze", json={"orders": legacy, "online": False}).json()
    assert prices(an)[pln_row["id"]] == 1000.0 and an["summary"]["fx_legacy"] == 1 and an["summary"]["repriced"] == 0


def test_sim_saved_table_keeps_foreign_price_so_it_follows_exchange_rate(sim_client):
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_pln": 4.25}})
    text = "DE 20095 Hamburg\tFR 75001 Paris\t10.12\t5,00\t3,50\t1050 km\t4 250 PLN\tFirma X\n"
    rows = c.post("/api/sim/parse", json={"text": text, "keep_history": False}).json()["orders"]
    assert c.post("/api/sim/tables", json={"name": "Tydzień 1", "orders": rows, "overwrite": False}).status_code == 200
    loaded = c.get("/api/sim/tables/Tydzień 1").json()["orders"]
    assert loaded[0]["price_orig"] == 4250 and loaded[0]["price_cur"] == "PLN" and loaded[0]["price_auto"] == 1000.0
    c.put("/api/sim/settings", json={"values": {"s_pln": 5.0}})
    an = c.post("/api/sim/analyze", json={"orders": loaded, "online": False}).json()
    assert an["orders"][0]["price_eur"] == 850.0 and an["summary"]["repriced"] == 1


def test_saved_orders_table_gets_fx_columns_on_old_database(tmp_path):
    """Baza założona przed przeliczaniem walut nie ma kolumn z kwotą i walutą: start sklepu je dodaje, a tabela zapisuje się i czyta z nimi i bez nich."""
    import sqlite3

    import pandas as pd
    from ltl.parsers import COLUMNS, FX_COLUMNS
    db = str(tmp_path / "old.db")
    Store(db)
    con = sqlite3.connect(db)
    for col in FX_COLUMNS:
        con.execute(f"ALTER TABLE saved_orders DROP COLUMN {col}")                 # tak wyglądała baza sprzed zmiany
    con.commit()
    con.close()
    st = Store(db)                                                                  # migracja dodaje brakujące kolumny
    row = {c: None for c in COLUMNS}
    row.update(id="T1", source="Timocom", start_country="DE", start_postal="20095", end_country="FR", end_postal="75001", weight_t=5.0, ldm=3.0,
               price_eur=850.0, status="OK", defaults_used="cena z PLN: 4 250 → 850 EUR", price_orig=4250.0, price_cur="PLN", price_auto=850.0)
    plain = pd.DataFrame([{k: row[k] for k in COLUMNS}])
    st.save_orders("bez walut", plain)                                              # tabela bez kolumn walutowych (Streamlit)
    assert list(st.load_orders("bez walut").columns) == COLUMNS
    assert st.load_orders("bez walut", with_fx=True)[list(FX_COLUMNS)].isna().all().all()
    st.save_orders("z walutami", pd.DataFrame([row]))
    got = st.load_orders("z walutami", with_fx=True).iloc[0]
    assert (got.price_orig, got.price_cur, got.price_auto) == (4250.0, "PLN", 850.0)
    assert list(st.load_orders("z walutami").columns) == COLUMNS                    # domyślny odczyt jak dawniej


def _short_rows():
    base = {"source": "Timocom", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "Do negocjacji",
            "start_country": "DE", "end_country": "FR", "start_postal": "10115", "end_postal": "75001", "price_eur": None}
    return [{**base, "id": "S1", "client": "Alfa", "ldm": 2.5, "distance_km": 180},                                   # krótka trasa, 1-3,9 LDM -> 300
            {**base, "id": "S2", "client": "Beta", "ldm": 5.0, "distance_km": 250, "start_postal": "04109", "end_postal": "77140"},   # 4-11,9 LDM -> 500
            {**base, "id": "L1", "client": "Gamma", "ldm": 5.0, "distance_km": 900, "start_postal": "80331", "end_postal": "69001"},   # dalej niż 300 km: stawka kraju (Europa 200 x 5)
            {**base, "id": "P1", "client": "Delta", "ldm": 6.0, "price_eur": 1500.0, "distance_km": 1050, "status": "OK", "start_postal": "90402", "end_postal": "33000"}]


def test_sim_short_route_estimates_are_described_and_follow_settings(sim_client):
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False, "s_estratio": 0.0}})
    ui = {f["key"]: f for g in c.get("/api/sim/settings").json()["groups"] for f in g["fields"]}
    assert {"s_sh_on", "s_sh_km", "s_sh_from", "s_sh_split", "s_sh_to", "s_sh_p1", "s_sh_p2"} <= set(ui) and ui["s_sh_km"]["when"] == {"key": "s_sh_on", "truthy": True}
    an = c.post("/api/sim/analyze", json={"orders": _short_rows(), "online": False}).json()
    by = {o["id"]: o for o in an["orders"]}
    assert (by["S1"]["price_used_eur"], by["S2"]["price_used_eur"], by["L1"]["price_used_eur"], by["P1"]["price_kind"]) == (300, 500, 1000, "oferta")
    assert by["S1"]["price_kind"] == "szacunek" and by["S1"]["price_rule"] == "krótka trasa do 300 km · 1–3,9 LDM" and by["S2"]["price_rule"].endswith("4–11,9 LDM")
    assert "trasa 180 km z oferty" in by["S1"]["price_note"] and "stała cena 300 EUR" in by["S1"]["price_note"]
    assert by["L1"]["price_rule"] == "Europa" and "5 LDM × 200 EUR/LDM = 1 000 EUR" in by["L1"]["price_note"]
    assert {r["rule"]: r["count"] for r in an["summary"]["est_rules"]} == {"krótka trasa do 300 km · 1–3,9 LDM": 1, "krótka trasa do 300 km · 4–11,9 LDM": 1, "Europa": 1}
    pool = {o["id"]: o for o in c.get("/api/pool").json()["orders"]}
    assert pool["S1"]["price_kind"] == "szacunek" and "stała cena 300 EUR" in pool["S1"]["price_note"] and pool["P1"]["price_kind"] == "oferta"
    # ranking: wariant z ofertami szacunkowymi opisuje je (id, cena, reguła, opis) i podaje ich udział w przychodzie
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()
    v = next(x for x in res["ltl"]["variants"] if set(x["order_ids"]) == {"S1", "S2", "P1"})
    e = next(x for x in v["estimated"] if x["id"] == "S1")
    assert e["price"] == 300 and e["rule"].startswith("krótka trasa") and "limit 300 km" in e["note"]
    assert sorted(v["estimated_ids"]) == ["S1", "S2"] and v["estimated_revenue"] == 800 and v["revenue"] == 2300      # 300 + 500 szacunku i 1500 z oferty
    assert next(x for x in res["ltl"]["variants"] if set(x["order_ids"]) == {"S2", "P1"})["estimated_revenue"] == 500
    # ustawienia: węższy limit i inne ceny zmieniają wynik od razu (S1: 180 km > 100 km -> stawka kraju 2,5 x 200 = 500 < minimum 500? = 500 wchodzi)
    c.put("/api/sim/settings", json={"values": {"s_sh_km": 100.0, "s_sh_p1": 111.0}})
    an2 = c.post("/api/sim/analyze", json={"orders": _short_rows(), "online": False}).json()
    by2 = {o["id"]: o for o in an2["orders"]}
    assert by2["S1"]["price_rule"] == "Europa" and by2["S1"]["price_used_eur"] == 500 and by2["S2"]["price_rule"] == "Europa"
    c.put("/api/sim/settings", json={"values": {"s_sh_km": 300.0, "s_sh_on": False}})
    an3 = c.post("/api/sim/analyze", json={"orders": _short_rows(), "online": False}).json()
    assert {o["id"]: o["price_rule"] for o in an3["orders"]}["S1"] == "Europa"                                   # wyłączona reguła = stare zachowanie


def test_estimated_price_is_kept_on_the_route_marked_exported_and_cleared_by_manual_price(client, tmp_path):
    import io

    import pandas as pd
    from openpyxl import load_workbook
    c, store, vid = client
    note = "Szacunek wg reguły „krótka trasa do 300 km”: trasa 180 km z oferty (limit 300 km), 2,5 LDM (przedział 1–3,9 LDM) → stała cena 300 EUR."
    pool = pd.DataFrame([{"id": "Z1", "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
                          "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3, "ldm": 2.5, "weight_t": 3.0, "price_eur": 300.0,
                          "price_used_eur": 300.0, "price_kind": "szacunek", "price_note": note, "price_rule": "krótka trasa do 300 km · 1–3,9 LDM"},
                         {"id": "Z2", "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
                          "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3, "ldm": 3.0, "weight_t": 3.0, "price_eur": 800.0,
                          "price_used_eur": 800.0, "price_kind": "oferta", "price_note": "", "price_rule": ""},
                         {"id": "Z3", "client": "N", "start_country": "DE", "start_postal": "20095", "end_country": "FR", "end_postal": "75001",
                          "start_lat": 53.5, "start_lon": 10.0, "end_lat": 48.8, "end_lon": 2.3, "ldm": 2.5, "weight_t": 3.0, "price_eur": 300.0,
                          "price_used_eur": 300.0, "price_kind": "szacunek", "price_note": note, "price_rule": "krótka trasa do 300 km · 1–3,9 LDM"}])
    store.save_pool("Domyślny", pool)
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["Z1", "Z2"]}).status_code == 200
    sheet = c.get(f"/api/variants/{new['variant_id']}").json()
    kids = {k["order_id"]: k for k in sheet["children"]}
    assert kids["Z1"]["price_estimated"] is True and kids["Z1"]["price_note"] == note and kids["Z1"]["price_rule"].startswith("krótka trasa")
    assert kids["Z2"]["price_estimated"] is False and kids["Z2"]["price_note"] == ""
    assert [e["id"] for e in sheet["estimated_orders"]] == ["Z1"] and sheet["estimated_orders"][0]["price"] == 300
    # eksport: komórka frachtu ma żółte tło i komentarz z opisem (zlecenie i trasa)
    data = c.get(f"/api/vehicles/{vid}/export.xlsx?scope=group").content
    ws = load_workbook(io.BytesIO(data))["Trasy i zlecenia"]
    cells = [row[7] for row in ws.iter_rows(min_row=2) if row[7].comment]
    assert len(cells) == 2 and any("CENA SZACUNKOWA" in x.comment.text and "stała cena 300 EUR" in x.comment.text for x in cells)
    assert any("ceny szacunkowe" in x.comment.text for x in cells)
    # ta sama cena zapisana ponownie nie zdejmuje oznaczenia; inna cena (ręczna) - tak
    ver = sheet["version"]
    r = c.patch(f"/api/variants/{new['variant_id']}/orders", json={"version": ver, "edits": [{"order_id": "Z1", "price_eur": 300}]})
    assert c.get(f"/api/variants/{new['variant_id']}").json()["children"][0]["price_estimated"] is True
    r = c.patch(f"/api/variants/{new['variant_id']}/orders", json={"version": r.json()["version"], "edits": [{"order_id": "Z1", "price_eur": 420}]})
    after = c.get(f"/api/variants/{new['variant_id']}").json()
    assert after["children"][0]["price_estimated"] is False and after["children"][0]["price_note"] == "" and after["estimated_orders"] == []
    z1 = next(r for r in c.get("/api/pool").json()["orders"] if r["id"] == "Z1")                   # cena wpisana w trasie jest też na liście zleceń (na stałe)
    assert z1["price_kind"] == "oferta" and z1["price_used_eur"] == 420 and z1["price_eur"] == 420 and z1["price_note"] == ""
    # to samo przez „Dane zleceń” (PATCH .../data)
    third = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{third['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["Z3"]})
    v3 = c.get(f"/api/variants/{third['variant_id']}").json()
    assert v3["children"][0]["price_estimated"] is True
    c.patch(f"/api/variants/{third['variant_id']}/orders/Z3/data", json={"version": v3["version"], "fields": {"price_eur": 350}})
    assert c.get(f"/api/variants/{third['variant_id']}").json()["children"][0]["price_estimated"] is False
    z3 = next(r for r in c.get("/api/pool").json()["orders"] if r["id"] == "Z3")
    assert z3["price_kind"] == "oferta" and z3["price_used_eur"] == 350


def test_optimize_stops_suggests_a_better_order_saves_with_version_check_and_is_stable(client):
    """„Optymalizuj trasę”: serwer proponuje kolejność (bez zapisu); zapis idzie przez PUT /stops; po zapisie kolejna próba mówi, że jest najlepiej."""
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    var, km0 = route["variant_id"], route["row"]["Km"]
    res = c.post(f"/api/variants/{var}/optimize", json={}).json()
    assert res["changed"] is True and res["version"] == route["version"] and sorted(res["order"]) == [0, 1, 2, 3] and res["saved_km"] > 500
    assert "Ułożono kolejność punktów" in res["message"] and "km" in res["message"]
    assert c.get(f"/api/variants/{var}").json()["version"] == route["version"]                   # sama propozycja niczego nie zapisuje
    assert c.put(f"/api/variants/{var}/stops", json={"version": res["version"], "order": res["order"]}).status_code == 200
    kinds = [s["kind"] for s in c.get(f"/api/variants/{var}/stops").json()["stops"]]
    assert kinds == ["L", "L", "U", "U"]                                                         # oba załadunki razem, potem rozładunki
    assert c.get(f"/api/variants/{var}").json()["row"]["Km"] < km0 - 500
    again = c.post(f"/api/variants/{var}/optimize", json={}).json()
    assert again["changed"] is False and again["order"] is None and "już najlepsza" in again["message"]
    # puste warianty i trasy z jednym zleceniem nie mają czego układać
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.post(f"/api/variants/{new['variant_id']}/optimize", json={}).json()["changed"] is False


def test_suggest_orders_for_a_route_ranks_by_extra_profit_and_inserts_at_the_best_place(client):
    """„Znajdź doładunek”: podpowiedzi z puli (objazd, naczepa, termin), zysk po dołożeniu liczony po trasie, dodanie w wyznaczone miejsce."""
    import pandas as pd
    c, store, vid = client
    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    var, profit0, km0 = route["variant_id"], route["row"]["Marża łącznie (€)"], route["row"]["Km"]
    base = dict(client="N", start_country="DE", start_postal="10117", end_country="FR", end_postal="75002", ldm=3.0, weight_t=4.0,
                load_date="2026-12-02", unload_date="2026-12-03", price_kind="oferta", price_note="", price_rule="")
    store.save_pool("Domyślny", pd.DataFrame([
        dict(base, id="Z1", start_lat=52.4, start_lon=13.3, end_lat=48.9, end_lon=2.4, price_eur=800.0, price_used_eur=800.0),            # prawie po drodze
        dict(base, id="Z2", start_lat=40.4, start_lon=-3.7, end_lat=38.7, end_lon=-9.1, price_eur=900.0, price_used_eur=900.0),          # Madryt -> Lizbona: za daleko
        dict(base, id="Z3", start_lat=52.4, start_lon=13.3, end_lat=48.9, end_lon=2.4, ldm=14.0, price_eur=900.0, price_used_eur=900.0),   # 14 LDM: nie mieści się
        dict(base, id="Z4", start_lat=52.4, start_lon=13.3, end_lat=48.9, end_lon=2.4, load_date="2026-12-20", unload_date="2026-12-22",
             price_eur=900.0, price_used_eur=900.0),                                                                                     # termin załadunku za daleko od zleceń trasy
        dict(base, id="Z5", start_lat=52.45, start_lon=13.35, end_lat=48.95, end_lon=2.45, price_eur=300.0, price_used_eur=300.0, price_kind="szacunek",
             price_note="Szacunek wg reguły „krótka trasa do 300 km”: ... → stała cena 300 EUR.", price_rule="krótka trasa do 300 km · 1–3,9 LDM"),
        dict(base, id="T0", start_lat=52.4, start_lon=13.3, end_lat=48.9, end_lon=2.4, price_eur=900.0, price_used_eur=900.0)]))              # już na trasie
    res = c.get(f"/api/variants/{var}/suggest?scope=group").json()
    assert res["version"] == route["version"] and res["pool"] == 6 and res["current"]["profit"] == profit0
    ids = [x["id"] for x in res["candidates"]]
    assert ids[0] == "Z1" and set(ids) == {"Z1", "Z5"}                                                  # Z2 (objazd), Z3 (naczepa), Z4 (termin), T0 (już na trasie) odpadają
    z1 = res["candidates"][0]
    assert z1["delta_profit"] > 150 and z1["add_km"] < 60 and z1["worsens_windows"] is False and z1["price_estimated"] is False
    assert z1["feasible"] is False                                                                      # trasa z fixtury sama jest poza oknami - kandydat jej nie pogarsza
    z5 = next(x for x in res["candidates"] if x["id"] == "Z5")
    assert z5["price_estimated"] is True and "stała cena 300 EUR" in z5["price_note"] and z5["price_rule"].startswith("krótka trasa")
    assert z1["delta_profit"] > z5["delta_profit"]                                                      # wyższa cena = większy zysk dodatkowy
    # dodanie w wyznaczone miejsce: załadunek i rozładunek w środku trasy, a nie na jej końcu
    r = c.post(f"/api/variants/{var}/orders?scope=group", json={"version": res["version"], "order_ids": ["Z1"],
                                                                "insert": {"order_id": "Z1", "load_at": z1["load_at"], "unload_at": z1["unload_at"]}})
    assert r.status_code == 200
    stops = [(s["kind"], s["order_id"]) for s in c.get(f"/api/variants/{var}/stops").json()["stops"]]
    assert ("L", "Z1") in stops and ("U", "Z1") in stops and stops.index(("L", "Z1")) < stops.index(("U", "Z1"))
    assert stops != [("L", "T0"), ("U", "T0"), ("L", "T1"), ("U", "T1"), ("L", "Z1"), ("U", "Z1")] or z1["load_at"] == 4
    after = c.get(f"/api/variants/{var}").json()
    assert after["row"]["Marża łącznie (€)"] > profit0 + 150 and abs(after["row"]["Marża łącznie (€)"] - z1["profit_after"]) < 1
    kid = next(k for k in after["children"] if k["order_id"] == "Z1")
    assert kid["price_estimated"] is False
    # zła pozycja albo zajęty numer = błąd, plan bez zmian
    bad = c.post(f"/api/variants/{var}/orders?scope=group", json={"version": after["version"], "order_ids": ["Z5"],
                                                                  "insert": {"order_id": "Z5", "load_at": 9, "unload_at": 2}})
    assert bad.status_code == 400 and c.get(f"/api/variants/{var}").json()["version"] == after["version"]
    # z zaznaczonym szacunkiem: znacznik przechodzi do planu
    ok = c.post(f"/api/variants/{var}/orders?scope=group", json={"version": after["version"], "order_ids": ["Z5"], "insert": {"order_id": "Z5", "load_at": 0, "unload_at": 0}})
    assert ok.status_code == 200 and next(k for k in c.get(f"/api/variants/{var}").json()["children"] if k["order_id"] == "Z5")["price_estimated"] is True
    assert c.get(f"/api/variants/{var}/stops").json()["stops"][0]["order_id"] == "Z5"


# ------------------------------------------------------------------ reguły ładunku (t/LDM, ciężkie oferty, limity 15,6 LDM / 26 t) i próg ceny 250 EUR
def test_cargo_and_price_threshold_settings_are_shared_and_in_the_panel(sim_client):
    c = sim_client[0]
    s = c.get("/api/sim/settings").json()
    groups = {g["id"]: g for g in s["groups"]}
    assert groups["cargo"]["shared"] is True and [f["key"] for f in groups["cargo"]["fields"]] == ["s_tpl", "s_tplwarn", "s_stdldm", "s_stdt", "s_maxldm", "s_maxt", "s_swapfix"]
    assert "s_minprice" in [f["key"] for f in groups["costs"]["fields"]] and [g["id"] for g in s["groups"]][:2] == ["costs", "cargo"]
    v = s["values"]
    assert (v["s_tpl"], v["s_tplwarn"], v["s_maxldm"], v["s_maxt"], v["s_minprice"]) == (1.75, 1.5, 15.6, 26.0, 250.0)
    c.post("/api/sim/formats", json={"name": "Ania"})
    c.put("/api/sim/settings", json={"format": "Ania", "values": {"s_maxldm": 13.6, "s_maxt": 24, "s_minprice": 0, "s_tpl": 1.8}})
    d = c.get("/api/sim/settings").json()["values"]                              # ustawienie wspólne: ten sam wynik w każdym formacie
    assert (d["s_maxldm"], d["s_maxt"], d["s_minprice"], d["s_tpl"]) == (13.6, 24.0, 0.0, 1.8)
    bad = c.put("/api/sim/settings", json={"values": {"s_maxldm": 999, "s_tplwarn": -3}}).json()["values"]
    assert bad["s_maxldm"] == 30.0 and bad["s_tplwarn"] == 0.0                   # zakresy jak w SPEC


def test_heavy_offers_are_marked_and_weight_converts_to_ldm_in_simulator_and_calculator(sim_client):
    c, store, vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows()
    rows[0] = {**rows[0], "weight_t": 12.0, "ldm": 3.0}                           # 4 t na 1 LDM: za dużo jak na 3 LDM
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    a1, b2 = (next(o for o in an["orders"] if o["id"] == i) for i in ("A1", "B2"))
    assert a1["ldm"] == 6.86 and a1["ldm_orig"] == 3.0 and a1["heavy"] is True and a1["exclusion"] == "" and "LDM 3 → 6,86" in a1["defaults_used"]
    assert b2["heavy"] is False and b2["ldm_orig"] is None and b2["ldm"] == 5.0
    pool = c.get("/api/pool").json()                                              # Kalkulator: ta sama oferta oznaczona jako ciężka
    assert next(o for o in pool["orders"] if o["id"] == "A1")["heavy"] is True and not next(o for o in pool["orders"] if o["id"] == "B2")["heavy"]
    assert pool["cargo"] == {"warn": 1.5, "t_per_ldm": 1.75}
    new = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    assert c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["A1", "B2"]}).status_code == 200
    kids = {k["order_id"]: k for k in c.get(f"/api/variants/{new['variant_id']}?scope=group").json()["children"]}
    assert kids["A1"]["heavy"] is True and kids["A1"]["t_per_ldm"] == 1.75 and kids["B2"]["heavy"] is False       # tabela tras: znacznik przy zleceniu
    # edycja wagi w tabeli: LDM przelicza się według 1 LDM = 1,75 t i serwer mówi, co zmienił
    ver = c.get(f"/api/variants/{new['variant_id']}?scope=group").json()["version"]
    r = c.patch(f"/api/variants/{new['variant_id']}/orders/B2/data?scope=group", json={"version": ver, "fields": {"weight_t": 14.0}}).json()
    assert r["ldm_recalc"] == {"from": 5.0, "to": 8.0, "weight_t": 14.0, "t_per_ldm": 1.75}
    kid = next(k for k in c.get(f"/api/variants/{new['variant_id']}?scope=group").json()["children"] if k["order_id"] == "B2")
    assert kid["LDM"] == 8.0 and kid["heavy"] is True
    r2 = c.patch(f"/api/variants/{new['variant_id']}/orders/B2/data?scope=group", json={"version": r["version"], "fields": {"weight_t": 5.0}}).json()
    assert "ldm_recalc" not in r2                                                 # lekki ładunek: LDM zostaje taki, jaki jest
    # ręcznie dodane zlecenie: waga większa niż wynika z LDM podnosi LDM
    man = {"start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001", "ldm": 2.0, "weight_t": 7.0, "price_eur": 500,
           "start_lat": 52.5, "start_lon": 13.4, "end_lat": 48.9, "end_lon": 2.35}
    assert c.post(f"/api/variants/{new['variant_id']}/orders?scope=group", json={"version": r2["version"], "manual": [man]}).status_code == 200
    plan_orders = {o["id"]: o for o in store.get_variant(new["variant_id"])["data"]["orders"]}
    assert plan_orders["M1"]["ldm"] == 4.0 and plan_orders["M1"]["weight_t"] == 7.0
    # przelicznik 0 w ustawieniach wspólnych wyłącza przeliczanie
    c.put("/api/sim/settings", json={"values": {"s_tpl": 0}})
    off = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    assert next(o for o in off["orders"] if o["id"] == "A1")["ldm"] == 3.0


def test_data_quality_flags_reach_simulator_and_calculator_and_orders_stay_in_the_search(sim_client):
    c, store, vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)"}})                    # okna czasowe zostają włączone (domyślnie)
    rows = _sim_rows()
    rows[0] = {**rows[0], "weight_t": 13.6, "ldm": 24.0, "load_date": "2026-12-16", "unload_date": "2026-12-14"}      # Timocom: zamienione kolumny i rozładunek przed załadunkiem
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    a1, b2 = (next(o for o in an["orders"] if o["id"] == i) for i in ("A1", "B2"))
    assert a1["swapped"] is True and (a1["weight_t"], a1["ldm"]) == (24.0, 13.6) and a1["date_issue"] is True and a1["exclusion"] == ""
    assert "zamienione miejscami" in a1["quality_note"] and "przed datą załadunku" in a1["quality_note"]
    assert b2["swapped"] is False and b2["date_issue"] is False and b2["quality_note"] == ""
    pool = c.get("/api/pool").json()["orders"]                                                              # Kalkulator: te same znaczniki w „Zleceniach z wyszukiwania”
    pa = next(o for o in pool if o["id"] == "A1")
    assert pa["swapped"] is True and pa["date_issue"] is True and "zamienione" in pa["quality_note"].lower() and next(o for o in pool if o["id"] == "B2")["quality_note"] == ""
    # ręczna poprawka daty i wagi w tabeli puli zdejmuje ostrzeżenia
    r = c.patch("/api/pool/orders/A1", json={"expect": {"start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001"},
                                              "fields": {"unload_date": "2026-12-18", "weight_t": 20.0}}).json()
    assert r["order"]["date_issue"] is False and r["order"]["swapped"] is False and r["order"]["quality_note"] == ""
    # wyłączone w ustawieniach: oferta zostaje „za duża dla naczepy”
    c.put("/api/sim/settings", json={"values": {"s_swapfix": False}})
    off = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    o1 = next(o for o in off["orders"] if o["id"] == "A1")
    assert o1["swapped"] is False and "za duże dla naczepy" in o1["exclusion"]
    c.put("/api/sim/settings", json={"values": {"s_swapfix": True}})
    # wyszukiwanie z oknami czasowymi: zlecenie z rozładunkiem przed załadunkiem może wejść do wariantu
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()
    assert res["windows"] is True and any("A1" in v["order_ids"] for v in res["ltl"]["variants"] + res["ftl"]["variants"])


def test_search_returns_all_checked_variants_for_the_firm_price_preview(sim_client):
    """Tabela rankingu zostaje przy ``s_topn`` wariantach; reszta sprawdzonych na drogach idzie w ``more`` (tylko do podglądu „bez szacunków”)."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False, "s_topn": 3, "s_ncheck": 20, "s_maxord": 2}})
    base = {"source": "Timocom", "weight_t": 2.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "OK", "ldm": 3.0, "distance_km": 1000,
            "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001"}
    rows = [{**base, "id": f"K{i}", "client": f"Klient{i}", "price_eur": 1000 + 100 * i, "start_postal": "10115" if i % 2 else "04109",
             "end_postal": "75001" if i % 3 else "77140", "weight_t": 2.0 + i / 10} for i in range(8)]
    rows += [{**base, "id": "NOPRICE", "client": "Szac", "price_eur": None, "ldm": 4.0}]                      # oferta bez ceny: dostaje szacunek
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()
    ltl = res["ltl"]
    assert len(ltl["variants"]) <= 3 and [v["rank"] for v in ltl["variants"]] == list(range(1, len(ltl["variants"]) + 1))
    assert len(ltl["more"]) > 0 and ltl["more"][0]["rank"] == len(ltl["variants"]) + 1                       # numeracja ciągła
    profits = [v["profit"] for v in ltl["variants"] + ltl["more"]]
    assert profits == sorted(profits, reverse=True)                                                          # główna tabela to początek tej samej listy
    key = ltl["more"][0]["key"]
    assert c.get(f"/api/sim/analysis/{an['analysis_id']}/map", params={"kind": "ltl", "key": key}).status_code == 200   # wariant z podglądu ma trasę na mapie
    ghosts = c.get(f"/api/sim/analysis/{an['analysis_id']}/ghosts", params={"kind": "ltl", "key": ltl["variants"][0]["key"]}).json()
    assert {g["rank"] for g in ghosts["ghosts"]} <= set(range(1, len(ltl["variants"]) + 1))                  # szare linie tylko dla wariantów z głównej tabeli
    assert all("profit_firm" in v and "estimated_ids" in v for v in ltl["variants"] + ltl["more"])


def test_new_vehicle_limits_and_one_time_migration_of_the_old_defaults(tmp_path):
    import sqlite3
    db = str(tmp_path / "v.db")
    s = Store(db)
    legacy = s.save_vehicle(name="Stary", max_ldm=13.6, max_weight_t=24.0)
    s.save_vehicle(name="Własny", max_ldm=10.0, max_weight_t=12.0)
    s.save_vehicle(name="Nowy")                                                  # bez limitów: nowe domyślne 15,6 LDM / 26 t
    v = s.vehicles().set_index("name")
    assert v.loc["Nowy", "max_ldm"] == 15.6 and v.loc["Nowy", "max_weight_t"] == 26.0
    with sqlite3.connect(db) as conn:                                            # baza sprzed zmiany: znacznika migracji jeszcze nie ma
        conn.execute("DELETE FROM meta WHERE key='vehicle_limits_v2'")
    v = Store(db).vehicles().set_index("name")
    assert v.loc["Stary", "max_ldm"] == 15.6 and v.loc["Stary", "max_weight_t"] == 26.0       # dawne domyślne dostają nowe limity
    assert v.loc["Własny", "max_ldm"] == 10.0 and v.loc["Własny", "max_weight_t"] == 12.0     # własne wartości zostają
    s.save_vehicle(legacy, max_ldm=13.6, max_weight_t=24.0)                      # ręczny powrót do dawnych wartości...
    assert Store(db).vehicles().set_index("name").loc["Stary", "max_ldm"] == 13.6             # ...nie jest cofany przez kolejny start
    from api.app import VehicleBody
    assert VehicleBody(name="x").max_ldm == 15.6 and VehicleBody(name="x").max_weight_t == 26.0


def test_pool_orders_are_editable_in_the_table_and_saved_in_the_simulator_too(sim_client):
    """„Zlecenia z wyszukiwania” w Kalkulatorze: edycja zleceniodawcy, ceny, wagi, LDM, dat i miejsc bezpośrednio w tabeli. Zmiana zostaje w puli i we wczytanych
    ofertach Symulatora (przeżyje kolejne wyszukiwanie), a waga większa niż wynika z LDM podnosi LDM (1 LDM = 1,75 t)."""
    c, store, vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows()
    store.save_sim_workspace("Domyślny", {"base": rows, "removed": [], "points": []})
    c.post("/api/sim/analyze", json={"orders": rows, "online": False})

    def pool(oid):
        return next(r for r in c.get("/api/pool").json()["orders"] if r["id"] == oid)

    def base(oid):
        return next(r for r in store.get_sim_workspace("Domyślny")["base"] if r["id"] == oid)
    a1 = pool("A1")
    expect = {k: a1[k] for k in ("start_country", "start_postal", "end_country", "end_postal")}
    r = c.patch("/api/pool/orders/A1", json={"expect": expect, "fields": {"client": "Nowy", "price_eur": 1700, "weight_t": 14.0, "load_date": "2026-12-11"}})
    assert r.status_code == 200
    out = r.json()
    assert out["order"]["client"] == "Nowy" and out["order"]["price_used_eur"] == 1700 and out["order"]["price_kind"] == "oferta"
    assert out["order"]["ldm"] == 8.0 and out["ldm_recalc"] == {"from": 6.0, "to": 8.0, "weight_t": 14.0, "t_per_ldm": 1.75} and out["order"]["heavy"] is True
    assert out["lists"] == {"pool": True, "workspace": True} and pool("A1")["load_date"][:10] == "2026-12-11"
    assert base("A1")["client"] == "Nowy" and base("A1")["price_eur"] == 1700 and base("A1")["ldm"] == 8.0 and base("A1")["weight_t"] == 14.0
    assert pool("B2")["price_used_eur"] == 1200 and base("B2")["price_eur"] == 1200                      # inne zlecenia nietknięte
    # lekki ładunek: LDM zostaje taki, jaki wpisano
    r = c.patch("/api/pool/orders/A1", json={"expect": expect, "fields": {"weight_t": 3.0, "ldm": 9.0}}).json()
    assert "ldm_recalc" not in r and r["order"]["ldm"] == 9.0 and r["order"]["heavy"] is False
    # nowe miejsce rozładunku: współrzędne i odległość szacunkowa liczą się od nowa, a kody w liście się zmieniają
    r = c.patch("/api/pool/orders/A1", json={"expect": expect, "fields": {"end_postal": "77140", "end_city": "Nemours"}}).json()
    assert r["order"]["end_postal"] == "77140" and r["order"]["end_lat"] == 52.5 and r["lists"]["workspace"] is True and base("A1")["end_postal"] == "77140"
    # błędne dane i nieistniejące zlecenie
    new_expect = {**expect, "end_postal": "77140"}
    assert c.patch("/api/pool/orders/A1", json={"expect": new_expect, "fields": {"ldm": 0}}).status_code == 400
    assert c.patch("/api/pool/orders/A1", json={"expect": new_expect, "fields": {"start_country": "X"}}).status_code == 400
    assert c.patch("/api/pool/orders/A1", json={"expect": new_expect, "fields": {"price_eur": -5}}).status_code == 400
    assert c.patch("/api/pool/orders/A1", json={"expect": new_expect, "fields": {"nieznane": 1}}).status_code == 400
    assert c.patch("/api/pool/orders/A1", json={"expect": expect, "fields": {"client": "Stare kody"}}).status_code == 400       # kody się zmieniły: to już inne zlecenie
    assert c.patch("/api/pool/orders/ZZ", json={"expect": expect, "fields": {"client": "X"}}).status_code == 400


# ------------------------------------------------------------------ kierowca trasy (lista rozwijana) i jedna dniówka, gdy trasy auta stykają się tego samego dnia
def _second_route_plan(start_day="2026-12-03", unload="2026-12-05"):
    p = w.new_plan()
    p["start_at"] = f"{start_day}T06:00:00"
    p["orders"].append(w.clean_order({
        "id": "N0", "client": "Klient", "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001", "ldm": 4, "weight_t": 6,
        "price_eur": 1200, "distance_km": 1000, "start_lat": 52.5, "start_lon": 13.4, "end_lat": 48.86, "end_lon": 2.35,
        "load_date": start_day, "unload_date": unload}))
    p["stops"] += [{"kind": "L", "order_id": "N0"}, {"kind": "U", "order_id": "N0"}]
    return p


def test_driver_day_is_charged_once_when_routes_meet_on_the_same_day_and_drivers_are_chosen_per_route(client):
    c, store, vid = client
    day = 300.0                                                                                           # s_day (domyślna dniówka kierowcy)
    rid2, _ = store.create_route("group", "", vid, _second_route_plan("2026-12-03"), by="Jan")           # pierwsza trasa kończy się 03.12, ta zaczyna się 03.12
    r1, r2 = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert r1["cost"].get("shared_day_credit") in (None, 0)
    assert r2["cost"]["shared_day_credit"] == day                                                        # jedna dniówka kierowcy (s_day) mniej
    assert abs(r2["cost"]["labor"] + day - r2["cost"]["days"] * day) < 0.01 and abs(r2["cost"]["profit"] - (r2["row"]["Łącznie (€)"] - r2["cost"]["total"])) < 0.01
    assert r2["row"]["Koszt razem (€)"] == round(r2["cost"]["total"], 2)                                  # arkusz pokazuje koszt już po uldze
    # inny dzień: pełny koszt pracy
    store.create_route("group", "", vid, _second_route_plan("2026-12-04", "2026-12-06"), by="Jan")
    r3 = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][2]
    assert r3["cost"].get("shared_day_credit") in (None, 0) and abs(r3["cost"]["labor"] - r3["cost"]["days"] * day) < 0.01
    # kierowcy: lista, wybór na trasie, dwóch różnych = dwie dniówki, ten sam (bez względu na wielkość liter) = jedna
    assert c.get("/api/drivers").json()["drivers"] == [] and c.get("/api/config").json()["drivers"] == []
    assert c.put(f"/api/routes/{r1['route_id']}/driver", json={"driver": "Jan Kowalski"}).json()["driver"] == "Jan Kowalski"
    assert c.put(f"/api/routes/{rid2}/driver", json={"driver": "Adam Nowak"}).status_code == 200
    assert [d["name"] for d in c.get("/api/drivers").json()["drivers"]] == ["Adam Nowak", "Jan Kowalski"] and c.get("/api/config").json()["drivers"] == ["Adam Nowak", "Jan Kowalski"]
    r1, r2, _ = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"]
    assert r1["driver"] == "Jan Kowalski" and r1["row"]["Kierowca"] == "Jan Kowalski" and r2["driver"] == "Adam Nowak"
    assert r2["cost"].get("shared_day_credit") in (None, 0) and abs(r2["cost"]["labor"] - r2["cost"]["days"] * day) < 0.01          # dwóch kierowców: bez ulgi
    c.put(f"/api/routes/{rid2}/driver", json={"driver": "jan  kowalski"})
    r2 = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][1]
    assert r2["driver"] == "jan kowalski" and r2["cost"]["shared_day_credit"] == day                       # ten sam kierowca (spacje i wielkość liter bez znaczenia): ulga wraca
    assert [d["name"] for d in c.get("/api/drivers").json()["drivers"]] == ["Adam Nowak", "Jan Kowalski"]     # nazwa z innej wielkości liter nie tworzy duplikatu
    # usunięcie z listy nie kasuje kierowcy na trasie; pusty wybór = brak kierowcy
    adam = next(d["id"] for d in c.get("/api/drivers").json()["drivers"] if d["name"] == "Adam Nowak")
    assert [d["name"] for d in c.delete(f"/api/drivers/{adam}").json()["drivers"]] == ["Jan Kowalski"]
    assert c.put(f"/api/routes/{rid2}/driver", json={"driver": ""}).json()["driver"] == "" and store.get_route(rid2)["driver"] == ""
    assert c.put("/api/routes/9999/driver", json={"driver": "X"}).status_code in (403, 404)
    assert c.post("/api/drivers", json={"name": "   "}).status_code == 422


def _sim_rows3():
    """Trzy zlecenia, które mieszczą się razem na naczepie (15 LDM), plus jedno kabotażowe (wykluczone)."""
    d4 = {"source": "Timocom", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "OK", "id": "D4", "client": "Delta",
          "start_country": "DE", "start_postal": "04109", "end_country": "FR", "end_postal": "75001", "ldm": 4.0, "price_eur": 1000, "distance_km": 1000}
    return _sim_rows() + [d4]


def test_sim_variant_edit_pins_manual_owned_detail_and_postal_check(sim_client):
    """Parytet ze Streamlitem: ręczna zmiana składu wariantu (wariant zostaje w rankingu), przypięte i posiadane zlecenia jako obowiązkowe,
    szczegóły wariantu z punktami pośrednimi i tabelą „krok po kroku”, diagnostyka kodu pocztowego oraz zapisane rankingi."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    an = c.post("/api/sim/analyze", json={"orders": _sim_rows3(), "online": False}).json()
    aid = an["analysis_id"]
    res = c.post("/api/sim/search", json={"analysis_id": aid}).json()
    keys = [v["key"] for v in res["ltl"]["variants"]]
    assert "A1+B2+D4" in keys and res["ltl"]["stats"]["evaluated"] and res["max_orders"] and res["max_ldm"] == 15.6
    assert all(v["manual"] is False for v in res["ltl"]["variants"])

    # szczegóły wariantu: trasa, koszty, harmonogram, krok po kroku (S, 1, 2, ...) i tabela zleceń
    d = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": "A1+B2+D4"}).json()
    assert d["vias"] == [] and len(d["map"]["legs"]) == len(d["map"]["stops"]) - 1 and d["kpis"]["revenue"] == 3700
    assert set(d["flags"]) <= {"A1", "B2", "D4"}                                  # znaczniki jakości tylko dla zleceń wariantu
    assert d["steps"][-1]["Zlecenie"] and [x["Zlecenie"] for x in d["orders_table"]] == [x["order_id"] for x in d["map"]["stops"] if x["kind"] == "L"]
    assert d["route"]["has_real"] is False and d["schedule"]["auto_start"] is True and d["kpis"]["day_cost"] > 0
    # punkt pośredni: dodanie, przesunięcie i usunięcie na wskazanym odcinku zmienia trasę i koszty
    base_km = d["kpis"]["total_km"]
    d2 = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": "A1+B2+D4", "vias": d["vias"],
                                                         "event": {"action": "add_via", "leg": 0, "lat": 53.5, "lon": 8.0}}).json()
    assert len(d2["vias"]) == 1 and d2["vias"][0]["leg"] == 0 and d2["kpis"]["total_km"] > base_km
    vid = d2["vias"][0]["id"]
    d3 = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": "A1+B2+D4", "vias": d2["vias"],
                                                         "event": {"action": "move_via", "id": vid, "lat": 52.0, "lon": 9.0}}).json()
    assert d3["vias"][0]["lat"] == 52.0
    assert c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": "A1+B2+D4", "vias": d3["vias"], "event": {"action": "reset"}}).json()["vias"] == []
    assert c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": "nie-ma"}).status_code == 410

    # ręczna zmiana składu: usunięcie D4 z wariantu zmienia go w miejscu i zapamiętuje jako ręczny
    e = c.post(f"/api/sim/analysis/{aid}/variant", json={"kind": "ltl", "key": "A1+B2+D4", "ids": ["A1", "B2"]}).json()
    assert e["key"] == "A1+B2" and "A1+B2+D4" not in [v["key"] for v in e["ranking"]["variants"] + e["ranking"]["more"]]
    mine = [v for v in e["ranking"]["variants"] + e["ranking"]["more"] if v["key"] == "A1+B2"]
    assert len(mine) == 1 and mine[0]["manual"] is True
    bad = c.post(f"/api/sim/analysis/{aid}/variant", json={"kind": "ltl", "key": "A1+B2", "ids": ["A1", "ZZ9"]}).json()
    assert "ZZ9" in bad["error"]                                                 # zlecenia nie ma już w wyszukiwaniu
    # „Ponów obliczenia”: ręczny wariant bierze udział w rankingu, także gdy jest stratny albo poza pierwszymi top_n
    again = c.post("/api/sim/search", json={"analysis_id": aid, "manual": [{"kind": "ltl", "ids": ["A1", "B2"]}]}).json()
    assert [v["manual"] for v in again["ltl"]["variants"] + again["ltl"]["more"] if v["key"] == "A1+B2"] == [True]

    # przypięte zlecenie jest obowiązkowe w każdym wariancie
    pinned = c.post("/api/sim/search", json={"analysis_id": aid, "fixed": ["D4"]}).json()
    assert pinned["fixed_applied"] == ["D4"] and pinned["ltl"]["variants"] and all("D4" in v["order_ids"] for v in pinned["ltl"]["variants"])

    # zlecenie posiadane: numer O1, jedzie w każdym wariancie, wpada do puli Kalkulatora i nie da się go usunąć z wariantu
    own = {"client": "Nasz klient", "country": "DE", "postal": "10115", "drop_country": "FR", "drop_postal": "75001", "ldm": 3, "weight": 2, "price": 800}
    owned = c.post("/api/sim/search", json={"analysis_id": aid, "owned": [own]}).json()
    assert owned["forced"] == ["O1"] and owned["own_orders"][0]["source"] == "Posiadane" and owned["ltl"]["variants"]
    assert all("O1" in v["order_ids"] for v in owned["ltl"]["variants"])
    k = owned["ltl"]["variants"][0]                                              # (stan analizy = ostatnie wyszukiwanie, więc odmowa przed kolejnym)
    refuse = c.post(f"/api/sim/analysis/{aid}/variant", json={"kind": "ltl", "key": k["key"], "ids": [i for i in k["order_ids"] if i != "O1"]}).json()
    assert "obowiązkowe" in refuse["error"]
    ok = c.post("/api/sim/search", json={"analysis_id": aid, "owned": [{**own, "postal": ""}]}).json()
    assert ok["forced"] == [] and any("kod pocztowy" in n for n in ok["point_notes"])

    # diagnostyka kodu pocztowego
    chk = c.post("/api/sim/geo/check", json={"country": "de", "postal": "10115", "online": False}).json()
    assert chk["src"] == "baza" and chk["candidates"] and chk["steps"] and chk["db"]["total"] == 5 and chk["country"] == "DE"
    assert c.post("/api/sim/geo/check", json={"country": "DE", "postal": "00000", "online": False}).json()["src"] == "kraj"
    assert c.get("/api/sim/geo/status").json()["db"]["total"] == 5

    # zapisane rankingi: widoczna tabela z wartościami z chwili zapisu, nazwy unikalne, usuwanie
    shown = [v["key"] for v in res["ltl"]["variants"]]
    plain = c.post("/api/sim/search", json={"analysis_id": aid}).json()
    saved = c.post("/api/sim/rankings", json={"analysis_id": aid, "kind": "ltl", "keys": shown, "name": "Tydzień 50", "firm": True}).json()
    assert saved["name"] == "Tydzień 50" and saved["rankings"][0]["n_rows"] == len(shown)
    assert c.post("/api/sim/rankings", json={"analysis_id": aid, "kind": "ltl", "keys": shown, "name": "Tydzień 50"}).status_code == 409
    assert c.post("/api/sim/rankings", json={"analysis_id": aid, "kind": "ltl", "keys": shown, "name": "Tydzień 50", "overwrite": True, "firm": True}).status_code == 200
    assert c.post("/api/sim/rankings", json={"analysis_id": aid, "kind": "ltl", "keys": shown, "name": "  "}).status_code == 400
    ld = c.get("/api/sim/rankings/Tydzień 50").json()
    assert "Zysk bez szac. (EUR)" in ld["columns"] and len(ld["rows"]) == len(plain["ltl"]["variants"]) and ld["rows"][0]["#"] == 1
    assert c.get("/api/sim/rankings/brak").status_code == 404
    assert c.delete("/api/sim/rankings/Tydzień 50").json()["rankings"] == []


def test_sim_steps_can_be_reordered_by_hand_and_numbering_matches_the_map(sim_client):
    """„Przebieg krok po kroku”: numery kroków = numery pinezek na mapie (S, 1, 2, ... także z punktem dodatkowym i powrotem), a kolejność przystanków można zmienić ręcznie
    (przeciąganie): ten sam skład i klucz wariantu, nowa trasa; odmowa dla rozładunku przed załadunkiem, przekroczonego limitu naczepy, ruszonego startu i nieaktualnej listy."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    an = c.post("/api/sim/analyze", json={"orders": _sim_rows3(), "online": False}).json()
    aid = an["analysis_id"]
    pt = {"country": "DE", "postal": "20095", "desc": "po drodze"}
    base = {"analysis_id": aid, "origin": {"country": "PL", "postal": "00-001"}, "points": [pt], "end": {"country": "PL", "postal": "00-001"}}
    res = c.post("/api/sim/search", json=base).json()
    assert res["ltl"]["variants"]
    key = next(v["key"] for v in res["ltl"]["variants"] if len(v["order_ids"]) >= 2)
    d = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": key}).json()
    stops = d["map"]["stops"]
    labels = [x["step"] for x in stops]
    assert labels[0] == "S" and labels[-1] == "R" and labels[1:-1] == [str(i) for i in range(1, len(stops) - 1)]     # S, 1, 2, 3... R: bez dziur (punkt dodatkowy też ma numer)
    assert any(x["kind"] == "W" for x in stops)
    assert [r["Krok"] for r in d["steps"]] == labels and len(d["steps_meta"]) == len(d["steps"])
    assert [(m["kind"], m["order_id"]) for m in d["steps_meta"]] == [(x["kind"], x["order_id"]) for x in stops]

    cur = [{"kind": x["kind"], "order_id": x["order_id"]} for x in stops]
    ok_order = c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": cur}).json()
    assert ok_order["key"] == key and ok_order["stops"] == cur and "error" not in ok_order

    # zamiana dwóch sąsiednich załadunków (jeśli się da) zmienia kolejność w odpowiedzi i w szczegółach, a klucz zostaje
    loads = [i for i, x in enumerate(cur) if x["kind"] == "L"]
    swapped = None
    for i in range(len(cur) - 1):
        a, b = cur[i], cur[i + 1]
        if a["kind"] == "L" and b["kind"] == "L":
            swapped = cur[:i] + [b, a] + cur[i + 2:]
            break
    assert swapped is not None and loads
    sw = c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": swapped}).json()
    assert "error" not in sw and sw["stops"] == swapped and sw["key"] == key
    assert [v for v in sw["ranking"]["variants"] + sw["ranking"]["more"] if v["key"] == key][0]["manual"] is True
    d2 = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": key}).json()
    assert [(m["kind"], m["order_id"]) for m in d2["steps_meta"]] == [(x["kind"], x["order_id"]) for x in swapped]
    assert [r["Krok"] for r in d2["steps"]] == labels                                             # numery nadal rosną po kolei, zmienia się tylko, co pod nimi stoi

    # odmowy
    first_u = next(i for i, x in enumerate(cur) if x["kind"] == "U")
    uid = cur[first_u]["order_id"]
    li = next(i for i, x in enumerate(cur) if x["kind"] == "L" and x["order_id"] == uid)
    bad = cur[:]
    bad[li], bad[first_u] = bad[first_u], bad[li]                                                 # rozładunek przed załadunkiem
    assert "rozładunek" in c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": bad}).json()["error"]
    assert "Start" in c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": cur[1:] + cur[:1]}).json()["error"]
    assert "Powrót" in c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": cur[:1] + cur[-1:] + cur[1:-1]}).json()["error"]
    assert "nie pasuje" in c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": key, "stops": cur[:-1]}).json()["error"]
    assert c.post(f"/api/sim/analysis/{aid}/variant/order", json={"kind": "ltl", "key": "nie-ma", "stops": cur}).status_code == 410

    # ręczna kolejność przeżywa „Ponów obliczenia” (klucz zapytania niesie ``stops``)
    again = c.post("/api/sim/search", json={**base, "manual": [{"kind": "ltl", "ids": list(sw["ids"]), "stops": swapped}]}).json()
    mine = [v for v in again["ltl"]["variants"] + again["ltl"]["more"] if v["key"] == key]
    assert len(mine) == 1 and mine[0]["manual"] is True
    d3 = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": key}).json()
    assert [(m["kind"], m["order_id"]) for m in d3["steps_meta"]] == [(x["kind"], x["order_id"]) for x in swapped]


def test_order_status_checked_keeps_the_marked_offer_when_the_same_load_is_on_both_exchanges(sim_client):
    """Status „Sprawdzone” / „Fix” (``prefer`` w analizie): ta sama oferta na Timocom i Trans.eu - bez statusu zostaje Timocom, ze statusem na Trans.eu zostaje Trans.eu;
    zmiana statusu daje nową analizę (inny wynik), a ten sam zestaw statusów - wynik z pamięci serwera."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    a1 = _sim_rows()[0]
    twin = {**a1, "id": "T9", "source": "Trans.eu", "client": "Alfa (Trans.eu)"}
    rows = [a1, twin, _sim_rows()[1]]
    plain = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    by = {o["id"]: o for o in plain["orders"]}
    assert by["A1"]["exclusion"] == "" and "duplikat A1" in by["T9"]["exclusion"] and "prefer" not in by["A1"]
    marked = c.post("/api/sim/analyze", json={"orders": rows, "online": False, "prefer": ["T9"]}).json()
    by2 = {o["id"]: o for o in marked["orders"]}
    assert by2["T9"]["exclusion"] == "" and "duplikat T9" in by2["A1"]["exclusion"]
    assert marked["analysis_id"] != plain["analysis_id"] and marked["summary"]["used"] == plain["summary"]["used"]
    again = c.post("/api/sim/analyze", json={"orders": rows, "online": False, "prefer": ["T9"]}).json()
    assert again["analysis_id"] != marked["analysis_id"] and {o["id"]: o["exclusion"] for o in again["orders"]} == {o["id"]: o["exclusion"] for o in marked["orders"]}
    none = c.post("/api/sim/analyze", json={"orders": rows, "online": False, "prefer": ["B2"]}).json()           # status zlecenia bez duplikatu nic nie zmienia
    assert {o["id"]: o["exclusion"] for o in none["orders"]} == {o["id"]: o["exclusion"] for o in plain["orders"]}


def test_fx_status_manual_refresh_and_the_automatic_switch(sim_client, monkeypatch):
    """Kursy z NBP: stan w API, „Pobierz teraz”, wyłączenie automatu (kursy ręczne, odświeżenie odmowne) i pola kursów w schemacie ustawień (aktywne tylko przy ręcznych kursach)."""
    from ltl import nbp
    c = sim_client[0]
    st = c.get("/api/sim/fx").json()
    assert st["auto"] is True and st["table"] == "" and st["rates"]["pln"] == 4.25 and st["from_nbp"] is False
    ui = c.get("/api/sim/settings").json()["groups"]
    fields = {f["key"]: f for g in ui for f in g["fields"]}
    assert fields["fx_status"]["kind"] == "fxstatus" and fields["s_fxauto"]["kind"] == "bool"
    assert all(fields[k]["when"] == {"key": "s_fxauto", "truthy": False} for k in ("s_pln", "s_gbp", "s_chf"))                  # pola kursów wyszarzone przy kursach z NBP
    table = [{"no": "246/A/NBP/2026", "effectiveDate": "2026-12-18", "rates": [{"code": "EUR", "mid": 4.447}, {"code": "GBP", "mid": 5.3045}, {"code": "CHF", "mid": 4.7825}]}]
    monkeypatch.setattr(nbp, "fetch_table", lambda timeout=10.0: nbp.parse_table(table))
    st = c.post("/api/sim/fx/refresh").json()
    assert st["from_nbp"] and st["rates"] == {"pln": 4.447, "gbp": 1.1928, "chf": 1.0754} and st["table"] == "246/A/NBP/2026"
    assert c.get("/api/sim/settings").json()["values"]["s_gbp"] == 1.1928
    # kursy ręczne: automat wyłączony, „Pobierz teraz” odmawia, wpisany kurs zostaje
    assert c.put("/api/sim/settings", json={"values": {"s_fxauto": False, "s_pln": 4.1}}).json()["values"]["s_pln"] == 4.1
    r = c.post("/api/sim/fx/refresh")
    assert r.status_code == 409 and "Włącz" in r.json()["detail"]["message"]
    assert c.get("/api/sim/fx").json()["auto"] is False and c.get("/api/sim/fx").json()["next_at"] is None
    # nowe wczytanie ofert w PLN idzie po kursie z ustawień
    assert c.get("/api/sim/settings").json()["values"]["s_pln"] == 4.1


def test_variant_goes_from_the_calculator_to_the_simulator_and_returns(sim_client):
    """Kalkulator -> Symulator: zlecenia wariantu jako obowiązkowe zlecenia posiadane (start, data, punkty), a po drugiej stronie trasa powrotna od końca wariantu
    z miejscem powrotu (baza auta) liczonym w kosztach każdego wariantu."""
    c, store, _vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False, "s_gap": 0}})         # daty załadunku trasy (grudzień 1.) i ofert (10.) nie są tu tematem
    fleet = c.get("/api/vehicles/1/fleet?scope=group").json()["routes"][0]
    var = fleet["variant_id"]
    # oferty wczytane wcześniej w Symulatorze: A1 to to samo zlecenie co T0 z Kalkulatora (DE 10115 -> FR 75001), więc nie może się powtórzyć
    c.put("/api/sim/workspace", json={"data": {"base": _sim_rows3(), "removed": [], "fixed": ["A1"], "banned": ["x"]}})
    assert c.post(f"/api/variants/{var}/to-simulator", json={"mode": "nieznany"}).status_code == 400
    r = c.post(f"/api/variants/{var}/to-simulator", json={"mode": "continue"}).json()
    assert r["format"] == "Domyślny" and r["hidden"] == ["A1"] and r["n_base"] == 4
    ws = c.get("/api/sim/workspace").json()
    assert [(o["country"], o["postal"], o["drop_country"], o["drop_postal"], o["price"]) for o in ws["owned"]] == [("DE", "10115", "FR", "75001", 1500), ("DE", "10115", "FR", "75001", 1000)]
    assert ws["removed"] == ["A1"] and ws["fixed"] == [] and ws["banned"] == [] and ws["points"] == [] and ws["returnTo"] is None
    assert ws["fromCalculator"]["route"] == fleet["code"] and ws["fromCalculator"]["orders"] == ["T0", "T1"] and ws["rev"]
    s = c.get("/api/sim/settings").json()["import"]
    assert (s["origin_country"], s["origin_postal"]) == ("PL", "62-800")                    # trasa startuje z bazy auta
    # Symulator szuka nowych zleceń wokół wariantu: zlecenia posiadane jadą w każdym wariancie
    an = c.post("/api/sim/analyze", json={"orders": ws["base"], "online": False, "removed": ws["removed"]}).json()
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "owned": ws["owned"], "points": ws["points"], "end": ws["returnTo"],
                                          "origin": {"country": s["origin_country"], "postal": s["origin_postal"]}}).json()
    assert res["forced"] == ["O1", "O2"] and res["ltl"]["variants"] and all({"O1", "O2"} <= set(v["order_ids"]) for v in res["ltl"]["variants"])
    assert res["returns"] is False and all(x["kind"] != "R" for x in res["ltl"]["variants"][0]["stops"])

    # trasa powrotna: start na końcu wariantu (FR 75001), po jego zakończeniu, powrót do bazy auta (PL 62-800)
    r2 = c.post(f"/api/variants/{var}/to-simulator", json={"mode": "return"}).json()
    ws2 = c.get("/api/sim/workspace").json()
    assert ws2["owned"] == [] and ws2["returnTo"] == {"country": "PL", "postal": "62-800"} and ws2["startManual"] is True and ws2["startAt"][:4] == "2026"
    assert ws2["fromCalculator"]["mode"] == "return" and r2["hidden"] == []
    s2 = c.get("/api/sim/settings").json()["import"]
    assert (s2["origin_country"], s2["origin_postal"]) == ("FR", "75001")
    # własne miejsce powrotu można podać
    c.post(f"/api/variants/{var}/to-simulator", json={"mode": "return", "return_to": {"country": "de", "postal": "10115"}})
    assert c.get("/api/sim/workspace").json()["returnTo"] == {"country": "DE", "postal": "10115"}
    an2 = c.post("/api/sim/analyze", json={"orders": _sim_rows3(), "online": False}).json()
    plain = c.post("/api/sim/search", json={"analysis_id": an2["analysis_id"]}).json()
    back = c.post("/api/sim/search", json={"analysis_id": an2["analysis_id"], "end": {"country": "PL", "postal": "62-800"}}).json()
    assert back["returns"] is True and back["ltl"]["variants"] and all(v["stops"][-1]["kind"] == "R" and v["stops"][-1]["postal"] == "62-800" for v in back["ltl"]["variants"])
    p_by = {v["key"]: v for v in plain["ltl"]["variants"] + plain["ltl"]["more"]}
    for v in back["ltl"]["variants"] + back["ltl"]["more"]:
        assert v["key"] not in p_by or (v["profit"] < p_by[v["key"]]["profit"] and v["km"] > p_by[v["key"]]["km"])         # powrót to dodatkowe puste km i koszty
    d = c.post(f"/api/sim/analysis/{an2['analysis_id']}/detail", json={"kind": "ltl", "key": back["ltl"]["variants"][0]["key"]}).json()
    assert d["steps"][-1]["Operacja"].endswith("Powrót") and d["map"]["stops"][-1]["kind"] == "R"


def test_one_order_database_edits_reach_every_copy_of_the_order(sim_client):
    """Jedna baza zleceń: zlecenie ma stały identyfikator (uid) od wczytania, a poprawka z Symulatora, z historii albo z Kalkulatora trafia do wszystkich jego kopii -
    historii ofert, zapisanych tabel, puli i stanu roboczego innych formatów oraz planów tras roboczych i w trakcie. Zakończone trasy zostają zamrożone."""
    c, store, vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows()
    uid = Store.order_uid(rows[0])
    for r in rows:
        r["uid"] = Store.order_uid(r)
    store.record_offers(pd_frame(rows))                                                 # oferta jest w historii pod odciskiem = uid
    assert store.history_row_by_uid(uid)["client"] == "Alfa"
    store.save_orders("Tydzień", pd_frame(rows))
    assert store.load_orders("Tydzień", with_fx=True).set_index("id").loc["A1", "uid"] == uid
    # analiza zachowuje uid i oddaje go w puli; plan zlecenia dodanego z puli też go ma
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    assert {o["id"]: o["uid"] for o in an["orders"]}["A1"] == uid and an["new_uids"] == {}
    pool_a1 = next(r for r in c.get("/api/pool").json()["orders"] if r["id"] == "A1")
    assert pool_a1["uid"] == uid
    route = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{route['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["A1"]})
    assert store.get_variant(route["variant_id"])["data"]["orders"][0]["uid"] == uid
    # inny format ma własną pulę i stan roboczy z tym samym zleceniem
    store.save_pool("Ania", pd_frame([{**rows[0], "price_used_eur": 1500.0}]))
    store.save_sim_workspace("Ania", {"base": [dict(rows[0])], "points": []})

    # 1) poprawka z Symulatora (tabela zleceń): własny stan Symulatora zmienia przeglądarka, serwer poprawia resztę bazy
    r = c.patch(f"/api/orders/{uid}", json={"origin": "sim", "format": "Domyślny", "fields": {"client": "Alfa Nowa", "price_eur": 1800, "load_date": "2026-12-11"}})
    assert r.status_code == 200 and r.json()["updated"]["history"] == 1 and r.json()["updated"]["saved"] == 1 and r.json()["updated"]["plans"] == 1
    h = store.history_row_by_uid(uid)
    assert h["client"] == "Alfa Nowa" and h["price_eur"] == 1800 and str(h["load_date"]) == "2026-12-11"
    assert store.load_orders("Tydzień", with_fx=True).set_index("id").loc["A1", "client"] == "Alfa Nowa"
    plan_o = store.get_variant(route["variant_id"])["data"]["orders"][0]
    assert plan_o["client"] == "Alfa Nowa" and plan_o["price_eur"] == 1800 and plan_o["load_date"] == "2026-12-11" and plan_o["dispatcher"] in ("", "Jan", "—")
    assert store.get_pool("Ania")[0][0]["price_used_eur"] == 1800 and store.get_sim_workspace("Ania")["base"][0]["client"] == "Alfa Nowa"
    assert next(x for x in store.get_pool("Domyślny")[0] if x["id"] == "A1")["client"] == "Alfa"      # własną pulę wywołującego zmienia jego analiza
    # 2) trasa zakończona jest zamrożona: poprawka jej nie rusza (ale trasa robocza z tym zleceniem - tak)
    done = c.post(f"/api/vehicles/{vid}/routes?scope=group").json()
    c.post(f"/api/variants/{done['variant_id']}/orders?scope=group", json={"version": 1, "order_ids": ["A1"]})
    fin = c.post(f"/api/routes/{done['route_id']}/status?scope=group", json={"status": "done", "force": True})
    assert fin.status_code == 200, fin.text
    frozen_before = store.get_variant(done["variant_id"])["data"]["orders"][0]["client"]
    assert frozen_before == "Alfa"                                                                        # dodana z puli (jej poprawia dopiero kolejna analiza), potem zamrożona
    # 3) poprawka z historii ofert (nic nie pomijamy) i dziennik zmian; zakończona trasa nadal bez zmian
    r = c.patch(f"/api/orders/{uid}", json={"origin": "history", "fields": {"ldm": 7.0, "client": "Alfa Po Historii"}})
    assert r.status_code == 200 and r.json()["updated"]["history"] == 1
    assert store.history_row_by_uid(uid)["ldm"] == 7.0 and next(x for x in store.get_pool("Domyślny")[0] if x["id"] == "A1")["ldm"] == 7.0
    assert store.get_variant(done["variant_id"])["data"]["orders"][0]["client"] == frozen_before
    assert store.get_variant(route["variant_id"])["data"]["orders"][0]["client"] == "Alfa Po Historii"
    log = c.get(f"/api/orders/{uid}/changes").json()["changes"]
    assert {(x["field"], x["origin"]) for x in log} >= {("client", "sim"), ("price_eur", "sim"), ("ldm", "history")}
    first = [x for x in log if x["field"] == "client" and x["origin"] == "sim"][0]
    assert first["old"] == "Alfa" and first["new"] == "Alfa Nowa"
    # 4) walidacja: komunikat po polsku, nic się nie zmienia
    bad = c.patch(f"/api/orders/{uid}", json={"origin": "sim", "fields": {"ldm": 0}})
    assert bad.status_code == 400 and "LDM" in bad.json()["detail"]
    assert c.patch(f"/api/orders/{uid}", json={"origin": "sim", "fields": {"start_country": "Niemcy"}}).status_code == 400
    assert c.patch(f"/api/orders/{uid}", json={"origin": "xyz", "fields": {"ldm": 3}}).status_code == 400
    # 5) poprawka z Kalkulatora (tabela tras) idzie tym samym torem: historia i inne plany
    ver = c.get(f"/api/variants/{route['variant_id']}").json()["version"]
    r = c.patch(f"/api/variants/{route['variant_id']}/orders", json={"version": ver, "format": "Domyślny", "edits": [{"order_id": "A1", "client": "Z Kalkulatora"}]})
    assert r.status_code == 200 and r.json()["lists"]["db"] >= 1
    assert store.history_row_by_uid(uid)["client"] == "Z Kalkulatora" and store.get_sim_workspace("Ania")["base"][0]["client"] == "Z Kalkulatora"
    assert store.get_variant(done["variant_id"])["data"]["orders"][0]["client"] == frozen_before         # zakończona nadal zamrożona


def pd_frame(rows):
    """Tabela zleceń w układzie parsers.COLUMNS (+ uid) z wierszy testowych."""
    import pandas as pd
    from ltl.parsers import COLUMNS
    df = pd.DataFrame(rows).reindex(columns=COLUMNS + ["uid", "price_used_eur"])
    for c in ("load_date", "unload_date"):
        df[c] = pd.to_datetime(df[c]).dt.date
    return df


def test_corrected_offer_returns_with_its_corrections_when_pasted_again(sim_client):
    """Jedna baza zleceń: oferta poprawiona ręcznie (np. dopisany zleceniodawca i poprawiona cena) po ponownym wklejeniu z giełdy wraca z poprawionymi
    wartościami, a w historii nie powstaje jej drugi wiersz."""
    c, store, _ = sim_client
    text = c.get("/api/sim/example").json()["text"] if "text" in c.get("/api/sim/example").json() else c.get("/api/sim/example").json()
    first = c.post("/api/sim/parse", json={"text": text, "files": [], "drop_no_price": False, "keep_history": True}).json()
    row = first["orders"][0]
    assert row["uid"] and first["recorded"]["new"] == len(first["orders"])
    n_hist = store.history_count()
    r = c.patch(f"/api/orders/{row['uid']}", json={"origin": "sim", "fields": {"client": "Poprawiony Klient", "price_eur": 4321}})
    assert r.status_code == 200 and r.json()["updated"]["history"] == 1
    again = c.post("/api/sim/parse", json={"text": text, "files": [], "drop_no_price": False, "keep_history": True}).json()
    same = next(o for o in again["orders"] if o["uid"] == row["uid"])
    assert same["client"] == "Poprawiony Klient" and same["price_eur"] == 4321 and "poprawione ręcznie" in same["defaults_used"]
    assert "poprawionymi" in again["note"]
    assert again["recorded"] == {"new": 0, "repeated": len(again["orders"])} and store.history_count() == n_hist       # ta sama oferta, bez duplikatu w historii
    untouched = next(o for o in again["orders"] if o["uid"] != row["uid"])
    assert "poprawione ręcznie" not in str(untouched["defaults_used"])


def test_long_calculations_report_progress_under_the_browser_id(sim_client, monkeypatch):
    """Pasek postępu jak w Streamlicie: przeglądarka nadaje identyfikator, serwer pod nim trzyma „zrobione / razem” (tu: ustalanie położenia kodów)."""
    from ltl import sim_service

    class SlowGeo(FakeGeo):
        def prefetch(self, pairs, progress=None):
            for i in range(1, 4):
                progress and progress(i, 3)
            return {"missing": 0}
    monkeypatch.setattr(sim_service, "Geocoder", SlowGeo)
    c = sim_client[0]
    assert c.get("/api/sim/progress/nic").json() == {}                              # nic się nie liczy pod tym identyfikatorem
    r = c.post("/api/sim/analyze", json={"orders": _sim_rows(), "online": False, "progress_id": "p1"})
    assert r.status_code == 200 and r.json()["analysis_id"]
    assert c.get("/api/sim/progress/p1").json() == {"phase": "geo", "done": 3, "total": 3}
    assert c.post("/api/sim/search", json={"analysis_id": r.json()["analysis_id"], "progress_id": "p2"}).status_code == 200     # pole opcjonalne
    assert c.post("/api/sim/analyze", json={"orders": _sim_rows(), "online": False}).status_code == 200                           # bez identyfikatora też działa


def test_map_data_describes_legs_and_other_variants_for_hover_tooltips(sim_client):
    """Dymki na mapie Symulatora: odcinek trasy ma opis (skąd, dokąd, km, godziny), a pozostałe warianty niosą skład, zysk, km i czas."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    aid = c.post("/api/sim/analyze", json={"orders": _sim_rows3(), "online": False}).json()["analysis_id"]
    res = c.post("/api/sim/search", json={"analysis_id": aid}).json()
    keys = [v["key"] for v in res["ltl"]["variants"]]
    d = c.post(f"/api/sim/analysis/{aid}/detail", json={"kind": "ltl", "key": keys[0]}).json()
    info = d["map"]["leg_info"]
    assert len(info) == len(d["map"]["legs"]) == len(d["map"]["stops"]) - 1
    assert info[0]["from_kind"] in ("L", "S") and info[0]["km"] >= 0 and info[0]["h"] >= 0 and info[0]["from"] and info[0]["to"]
    assert any(i["from"].startswith("A1 DE") or i["to"].startswith("A1 FR") for i in info)             # podpis = numer zlecenia + miejsce
    mp = c.get(f"/api/sim/analysis/{aid}/map", params={"kind": "ltl", "key": keys[0]}).json()
    assert len(mp["leg_info"]) == len(mp["legs"])
    ghosts = c.get(f"/api/sim/analysis/{aid}/ghosts", params={"kind": "ltl", "key": keys[0]}).json()["ghosts"]
    assert ghosts and all({"profit", "revenue", "km", "days"} <= set(g) and g["ids"] for g in ghosts)


def test_analysis_is_remembered_for_identical_data_so_a_page_refresh_does_not_recompute(sim_client, monkeypatch):
    """Odświeżenie strony wysyła te same oferty: kwalifikacja (ceny, duplikaty, położenie kodów) nie liczy się drugi raz, a ranking jest z pamięci.
    Każde wywołanie dostaje własny numer analizy. Zmiana danych albo ustawień, „fresh” (ponowne ustalanie położenia) i ręczne współrzędne liczą od nowa."""
    import ltl.sim_service as ss
    calls = {"n": 0}
    real = ss.analyze_orders

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    monkeypatch.setattr(ss, "analyze_orders", counting)
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows3()

    def analyze(orders=None, **extra):
        return c.post("/api/sim/analyze", json={"orders": orders if orders is not None else rows, "online": False, **extra}).json()
    first = analyze()
    assert calls["n"] == 1 and first["analysis_id"]
    again = analyze()                                                              # F5: te same dane
    assert calls["n"] == 1 and again["analysis_id"] != first["analysis_id"]
    assert again["orders"] == first["orders"] and again["summary"] == first["summary"]
    pool = {o["id"] for o in c.get("/api/pool").json()["orders"]}                  # pula Kalkulatora to nadal ostatnia analiza
    assert pool == {o["id"] for o in first["orders"] if o["exclusion"] == ""} and pool
    ranking = c.post("/api/sim/search", json={"analysis_id": again["analysis_id"]}).json()        # nowy numer analizy ma własne wyszukiwanie
    assert ranking["ltl"]["variants"]
    assert c.post(f"/api/sim/analysis/{again['analysis_id']}/detail", json={"kind": "ltl", "key": ranking["ltl"]["variants"][0]["key"]}).status_code == 200
    # analiza bez wyszukiwania (np. tuż po odświeżeniu): pytania o wariant dostają 410 (przeglądarka ponawia), a nie 500
    third = analyze()
    assert calls["n"] == 1
    r = c.post(f"/api/sim/analysis/{third['analysis_id']}/detail", json={"kind": "ltl", "key": ranking["ltl"]["variants"][0]["key"]})
    assert r.status_code == 410
    # fresh = policz od nowa; zmiana danych, usunięcia i ustawień też
    analyze(fresh=True)
    assert calls["n"] == 2
    changed = [{**r, "price_eur": 1234} if r["id"] == "A1" else r for r in rows]
    analyze(changed)
    assert calls["n"] == 3
    analyze(removed=["A1"])
    assert calls["n"] == 4
    c.put("/api/sim/settings", json={"values": {"s_estratio": 1.5}})
    analyze()
    assert calls["n"] == 5
    analyze()
    assert calls["n"] == 5                                                         # po zmianie ustawień kolejne identyczne wczytanie znów jest z pamięci
    # kursy: przeliczone ceny i nowe uid są liczone dla przesłanych wierszy, nie biorą się z pamięci
    again2 = analyze()
    assert again2["repriced"] == [] and again2["summary"]["repriced"] == 0 and again2["new_uids"].keys() == analyze()["new_uids"].keys()


def test_analysis_key_changes_with_manual_coordinates_and_postal_database(tmp_path):
    """Ręcznie wpisane współrzędne kodu (z dowolnego miejsca: Streamlit, API) albo podmiana lokalnej bazy kodów unieważniają zapamiętaną kwalifikację."""
    import pandas as pd
    from ltl.geo import Geocoder
    from ltl.sim_service import SimService, build_params
    from ltl.settings import defaults
    p = build_params(defaults(), None)
    df = pd.DataFrame({"id": ["A"], "start_postal": ["10115"]})
    cache = tmp_path / "geo.json"
    g = Geocoder(online=False, cache_path=cache)
    k0 = SimService._analysis_key("Domyślny", p, df, False, g)
    assert k0 == SimService._analysis_key("Domyślny", p, df, False, Geocoder(online=False, cache_path=cache))          # ten sam stan = ten sam odcisk
    assert k0 != SimService._analysis_key("Domyślny", p, df, True, g)                                                  # tryb online też się liczy
    g.set_manual("DE", "10115", 52.52, 13.4)
    k1 = SimService._analysis_key("Domyślny", p, df, False, Geocoder(online=False, cache_path=cache))
    assert k1 != k0
    g2 = Geocoder(online=False, cache_path=cache)
    g2.set_manual("DE", "10115", 52.53, 13.41)                                                                          # inna wartość tego samego wpisu
    assert SimService._analysis_key("Domyślny", p, df, False, Geocoder(online=False, cache_path=cache)) != k1


def test_identical_cargo_offered_with_different_addresses_is_one_duplicate(sim_client):
    """Ukryte duplikaty: T1573 (Le Pradet), T1163 (Meyrargues) i T1579 (Clarensac) -> północne Niemcy mają tę samą wagę, LDM, cenę i datę, ale różne adresy
    (załadunki w odległości 70-160 km) - to jedna oferta rozesłana z kilkoma adresami. Zostaje jedna, reszta ma powód „identyczny ładunek”; promień 0 wyłącza regułę."""
    c = sim_client[0]
    base = {"source": "Timocom", "weight_t": 4.01, "ldm": 2.29, "price_eur": 2000.0, "load_date": "2026-12-16", "unload_date": "2026-12-17", "status": "OK",
            "start_country": "FR", "end_country": "DE", "client": ""}
    rows = [{**base, "id": "T1573", "start_postal": "83220", "end_postal": "22867"}, {**base, "id": "T1163", "start_postal": "13650", "end_postal": "24576"},
            {**base, "id": "T1579", "start_postal": "30870", "end_postal": "21726"},
            {**base, "id": "T9", "start_postal": "77140", "end_postal": "10115", "weight_t": 4.5, "ldm": 2.6}]            # inne miejsca, waga i LDM: osobne zlecenie
    c.put("/api/sim/settings", json={"values": {"s_cab": True, "s_dup": True}})
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    by = {o["id"]: o for o in an["orders"]}
    kept = [i for i in ("T1573", "T1163", "T1579") if by[i]["exclusion"] == ""]
    assert kept == ["T1573"] and "T9" not in kept and by["T9"]["exclusion"] == ""                                       # zostaje pierwsza z identycznych, osobne zlecenie też
    for i in ("T1163", "T1579"):
        assert by[i]["exclusion"].startswith("duplikat T1573 (identyczny ładunek") and "200 km" in by[i]["exclusion"]
    assert by["T1573"]["dup_also"].count("T1163") == 1 and "T1579" in by["T1573"]["dup_also"]
    assert {"reason": "duplikat", "count": 2} in an["summary"]["reasons"]
    assert [r["reason"] for r in an["summary"]["reasons"]] == ["duplikat"]                                              # przecinki w nawiasie nie tworzą osobnych powodów („LDM”, „cena i data”...)
    # promień 100 km: Clarensac (160 km od Le Pradet) zostaje osobno, Meyrargues (70 km) wciąż jest duplikatem
    c.put("/api/sim/settings", json={"values": {"s_dtwin": 100}})
    by = {o["id"]: o for o in c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()["orders"]}
    assert by["T1163"]["exclusion"].startswith("duplikat T1573") and by["T1579"]["exclusion"] == ""
    c.put("/api/sim/settings", json={"values": {"s_dtwin": 0}})                                                         # wyłączone: wszystkie trzy zostają
    by = {o["id"]: o for o in c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()["orders"]}
    assert all(by[i]["exclusion"] == "" for i in ("T1573", "T1163", "T1579"))


def test_twin_cargo_rule_is_conservative_about_what_counts_as_identical():
    import pandas as pd
    from ltl.duplicates import DupParams, find_twin_cargo
    row = dict(start_country="FR", end_country="DE", weight_t=4.01, ldm=2.29, price_eur=2000.0, load_date="2026-12-16", start_geo="baza", end_geo="baza")

    def frame(*specs):
        return pd.DataFrame([{**row, "id": f"T{n}", **kw} for n, kw in enumerate(specs, start=1)])
    near = dict(start_lat=43.0, start_lon=6.0, end_lat=53.6, end_lon=9.8)
    near2 = dict(start_lat=43.6, start_lon=5.5, end_lat=53.9, end_lon=9.9)
    prio = lambda df: pd.Series([1.0] * len(df), index=df.index)
    p = DupParams(twin_km=200.0)
    df = frame(near, near2)
    assert find_twin_cargo(df, prio(df), p) == {1: "T1 (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do 200 km)"}
    assert find_twin_cargo(df, prio(df), DupParams()) == {}                                                             # domyślnie wyłączone (twin_km = 0)
    for bad in (dict(weight_t=4.02), dict(ldm=2.3), dict(price_eur=1990.0), dict(end_country="NL"), dict(load_date="2026-12-20")):
        d = frame(near, {**near2, **bad})
        d["load_date"] = pd.to_datetime(d["load_date"])
        assert find_twin_cargo(d, prio(d), p) == {}, bad                                                                 # inna waga / LDM / cena / kraj / data nie jest tym samym ładunkiem
    far = frame(near, dict(start_lat=48.8, start_lon=2.3, end_lat=53.9, end_lon=9.9))                                    # Paryż: poza promieniem 200 km od załadunku
    assert find_twin_cargo(far, prio(far), p) == {}
    ftl = frame(dict(near, ldm=13.6, weight_t=24.0), dict(near2, ldm=13.6, weight_t=24.0))                              # FTL: identyczne liczby są normalne
    assert find_twin_cargo(ftl, prio(ftl), p) == {}
    noprice = frame(dict(near, price_eur=float("nan")), dict(near2, price_eur=float("nan")))
    assert find_twin_cargo(noprice, prio(noprice), p) == {}                                                              # bez ceny z oferty nie ma dowodu
    approx = frame(dict(near, start_geo="kraj"), near2)
    assert find_twin_cargo(approx, prio(approx), p) == {}                                                                # punkt „ze środka kraju” nic nie mówi o położeniu
    best = frame(near, near2)
    assert find_twin_cargo(best, pd.Series([1.0, 9.0], index=best.index), p) == {0: "T2 (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do 200 km)"}   # zostaje wyższy priorytet


def test_search_result_is_remembered_for_identical_data_and_ignores_client_names(sim_client, monkeypatch):
    """To samo wyszukiwanie (odświeżenie strony, poprawa nazwy zleceniodawcy) nie liczy się drugi raz; zmiana ceny liczy od nowa. Wyniku z awarii serwera tras
    (ranking szacunkowy) nie pamiętamy."""
    import ltl.sim_service as ss
    from ltl.geo import haversine_km
    from ltl.ranking import Ranked
    from ltl.route_edit import evaluate_route
    calls = {"find": 0, "rank": 0}
    real_find = ss.find_best_combinations

    def counting_find(*a, **k):
        calls["find"] += 1
        return real_find(*a, **k)

    def fake_rank(cands, cost, get_route, n, workers=4, progress=None, sched=None):           # trasy „po drogach” z atrapy (odcinki 1,2 x linia prosta)
        calls["rank"] += 1
        out = []
        for v in cands:
            legs = []
            for x, y in zip(v.stops, v.stops[1:]):
                km = float(haversine_km(x.lat, x.lon, y.lat, y.lon)) * 1.2
                legs.append(Leg(km=km, hours=km / 65, shape=[(x.lat, x.lon), (y.lat, y.lon)], maneuvers=[]))
            route = RouteResult(legs=legs, provider="test", is_real=True)
            out.append(Ranked(v, route, evaluate_route(v, route, cost, sched)))
        return sorted(out, key=lambda r: -r.ev["profit"])
    monkeypatch.setattr(ss, "find_best_combinations", counting_find)
    monkeypatch.setattr(ss, "rank_by_real_routes", fake_rank)
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})

    def run(rows):
        aid = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()["analysis_id"]
        return aid, c.post("/api/sim/search", json={"analysis_id": aid}).json()
    rows = _sim_rows3()
    aid1, first = run(rows)
    assert calls["find"] >= 1 and first["ltl"]["variants"]
    n_find = calls["find"]
    aid2, second = run(rows)                                                    # nowa analiza, te same dane: wynik z pamięci
    assert calls["find"] == n_find and [v["key"] for v in second["ltl"]["variants"]] == [v["key"] for v in first["ltl"]["variants"]]
    d = c.post(f"/api/sim/analysis/{aid2}/detail", json={"kind": "ltl", "key": second["ltl"]["variants"][0]["key"]}).json()      # a pytania o wariant działają na nowej analizie
    assert d["kpis"]["profit"] == second["ltl"]["variants"][0]["profit"]
    renamed = [{**r, "client": "Zupełnie Inny"} if r["id"] == "A1" else r for r in rows]
    aid3, third = run(renamed)                                                  # sama nazwa zleceniodawcy nie unieważnia wyniku, ale widać ją w rankingu
    assert calls["find"] == n_find
    assert any("Zupełnie Inny" in v["clients"] for v in third["ltl"]["variants"] if "A1" in v["order_ids"])
    assert [v["profit"] for v in third["ltl"]["variants"]] == [v["profit"] for v in first["ltl"]["variants"]]
    aid4, fourth = run([{**r, "price_eur": 2500} if r["id"] == "A1" else r for r in rows])        # inna cena: liczymy od nowa
    assert calls["find"] > n_find
    assert max(v["profit"] for v in fourth["ltl"]["variants"]) != max(v["profit"] for v in first["ltl"]["variants"])
    # zmiana ustawienia kosztów też unieważnia pamięć
    n_find = calls["find"]
    c.put("/api/sim/settings", json={"values": {"s_fuel": 2.9}})
    run(rows)
    assert calls["find"] > n_find


def test_return_trip_is_compared_with_driving_back_empty(sim_client):
    """Z miejscem powrotu: ranking zna koszt pustego przejazdu, pokazuje też pojedyncze zlecenie i nie chowa wariantu lepszego niż pusty powrót."""
    c, _store, _vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False, "s_gap": 0}})
    rows = _sim_rows3()[:1]
    rows[0]["price_eur"] = 300                     # poniżej kosztu trasy, ale dużo lepiej niż powrót na pusto
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    origin = {"country": "DE", "postal": "10115"}
    plain = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "origin": origin}).json()["ltl"]
    assert plain["variants"] == [] and plain["empty_run"] is None          # bez powrotu jak dotąd: potrzeba dwóch zleceń
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "origin": origin, "end": {"country": "FR", "postal": "75001"}}).json()["ltl"]     # ładunek po drodze do domu
    empty = res["empty_run"]
    assert empty["cost"] > 0 and empty["km"] > 0
    best = res["variants"][0]
    assert best["order_ids"] == [rows[0]["id"]]
    assert best["profit"] < 0 and best["profit"] > -empty["cost"] and res["all_loss"] is False       # strata, ale mniejsza niż przy pustym powrocie


def test_oversize_cargo_stays_in_variants_and_is_marked(sim_client):
    """Ponadgabaryt zostaje w wyszukiwaniu (domyślnie), a wariant, jego szczegóły i tabela zleceń mówią który ładunek i dlaczego."""
    c, _store, _vid = sim_client
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    rows = _sim_rows3()
    rows[0]["description"] = "traktor szer 2,9 m"
    an = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    mine = next(o for o in an["orders"] if o["id"] == "A1")
    assert not mine["exclusion"] and mine["oversize"] == "szer. 2,9 m"
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"]}).json()["ltl"]
    v = next(v for v in res["variants"] if "A1" in v["order_ids"])
    assert [c_ for c_ in v["checks"] if c_["code"] == "oversize"] == [{"id": "A1", "code": "oversize", "why": "szer. 2,9 m"}]
    d = c.post(f"/api/sim/analysis/{an['analysis_id']}/detail", json={"kind": "ltl", "key": v["key"]}).json()
    assert d["checks"] == v["checks"] and "oversize" in d["flags"]["A1"]
    c.put("/api/sim/settings", json={"values": {"s_oversize": True}})
    an2 = c.post("/api/sim/analyze", json={"orders": rows, "online": False}).json()
    assert "ponadgabaryt" in next(o for o in an2["orders"] if o["id"] == "A1")["exclusion"]


def test_big_load_domestic_offer_and_possible_extra_points_are_kept_and_marked(sim_client):
    """Zgłoszenie spedytora: ładunek ponad 13,6 LDM / 24 t (w limicie 15,6 / 26) i możliwe dodatkowe punkty są liczone, ale oznaczone,
    a oferta PL -> PL nie jest kabotażem."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": False}})
    a1, b2, _ = _sim_rows()
    a1.update(ldm=14.2, weight_t=24.5, distance_km=2600, load_type="LTL")          # z kodów ok. 1100 km: coś jest po drodze
    b2.update(description="2 rozładunki w okolicy Paryża")
    pl = {**b2, "id": "P1", "client": "Krajowa", "start_country": "PL", "start_postal": "00-001", "end_country": "PL",
          "end_postal": "60-001", "ldm": 4.0, "price_eur": 500, "description": "", "distance_km": 0}
    an = c.post("/api/sim/analyze", json={"orders": [a1, b2, pl], "online": False}).json()
    by = {o["id"]: o for o in an["orders"]}
    assert not by["P1"]["exclusion"]                                               # PL -> PL zostaje
    assert not by["A1"]["exclusion"] and by["A1"]["over_std"] == "14,2 LDM (zwykła naczepa 13,6), 24,5 t (zwykła naczepa 24)"
    assert by["A1"]["extra_points"].startswith("w ofercie 2600 km, z kodów ok. ")
    assert by["B2"]["extra_points"] == "w opisie „2 rozładunki”" and not by["B2"]["over_std"] and not by["P1"]["extra_points"]

    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "origin": None}).json()
    rows = res["ltl"]["variants"] + res["ftl"]["variants"]
    mine = [v for v in rows if "A1" in v["order_ids"]]
    assert mine, "duży ładunek bierze udział w wariantach"
    codes = {(x["id"], x["code"]) for x in mine[0]["checks"]}
    assert ("", "over_std") in codes and ("A1", "extra_points") in codes
    kind = "ftl" if mine[0] in res["ftl"]["variants"] else "ltl"
    d = c.post(f"/api/sim/analysis/{an['analysis_id']}/detail", json={"kind": kind, "key": mine[0]["key"]}).json()
    assert d["checks"] == mine[0]["checks"] and "over_std" in d["flags"]["A1"]
    assert d["kpis"]["profit_per_day"] == pytest.approx(d["kpis"]["profit"] / max(d["kpis"]["route_days"], 1))


def test_profit_per_day_counts_every_day_on_the_road_including_waiting(sim_client):
    """Zysk/dzień dzieli przez dni na trasie (z czekaniem na okna), a nie przez same dni pracy."""
    c = sim_client[0]
    c.put("/api/sim/settings", json={"values": {"s_provider": "Brak (linie proste)", "s_win": True, "s_gap": 7}})
    a1, b2, _ = _sim_rows()
    a1.update(load_date="2026-12-10", unload_date="2026-12-16", load_type="LTL")
    b2.update(load_date="2026-12-14", unload_date="2026-12-15", load_type="LTL")          # po drodze, ale załadunek dopiero za 4 dni
    an = c.post("/api/sim/analyze", json={"orders": [a1, b2], "online": False}).json()
    res = c.post("/api/sim/search", json={"analysis_id": an["analysis_id"], "origin": None}).json()
    v = next(x for x in res["ltl"]["variants"] if len(x["order_ids"]) == 2)
    d = c.post(f"/api/sim/analysis/{an['analysis_id']}/detail", json={"kind": "ltl", "key": v["key"]}).json()
    k = d["kpis"]
    assert k["route_days"] > k["days"] >= 1                                               # auto stoi dłużej, niż trwa sama praca
    assert v["days"] == k["route_days"] and v["profit_per_day"] == pytest.approx(v["profit"] / k["route_days"])
