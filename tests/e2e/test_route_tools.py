"""Narzędzia trasy w Kalkulatorze: „Optymalizuj trasę”, „Znajdź doładunek”, okno „Koszty i czas”, edycja wartości zleceń w tabeli (Kalkulator i Symulator)."""
import json
import re
import urllib.request

import pandas as pd

from tests.e2e.conftest import poll


def _open(page, s):
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")


def _kinds(s, variant_id):
    return [(x["kind"], x["order_id"]) for x in s.api(f"/api/variants/{variant_id}/stops")["stops"]]


def test_optimize_route_reorders_stops_and_can_be_undone(make_stack, page):
    s = make_stack()
    first = s.fleet()[0]
    var = first["variant_id"]
    assert _kinds(s, var) == [("L", "T1"), ("U", "T1"), ("L", "T2"), ("U", "T2")]          # zlecenia jedno po drugim: powrót z GB po drugi załadunek
    km0 = first["row"]["Km"]
    _open(page, s)
    page.get_by_title("Szczegóły trasy").first.click()
    page.get_by_role("button", name="Przebieg trasy").click()
    page.get_by_role("button", name="Optymalizuj trasę").click()
    page.get_by_text(re.compile("Ułożono kolejność punktów")).wait_for()
    assert poll(lambda: [k for k, _ in _kinds(s, var)] == ["L", "L", "U", "U"])             # oba załadunki w Niemczech, potem rozładunki w GB
    assert poll(lambda: s.fleet()[0]["row"]["Km"] < km0 - 500, timeout=30)
    page.get_by_role("button", name="Cofnij").last.click()                                  # Cofnij przywraca dokładnie poprzednią kolejność
    assert poll(lambda: _kinds(s, var) == [("L", "T1"), ("U", "T1"), ("L", "T2"), ("U", "T2")], timeout=30)
    page.get_by_text(re.compile("Cofnięto: kolejność punktów")).wait_for()                   # interfejs ma już nową wersję trasy (sam zapis w bazie to za wcześnie:
    page.get_by_role("button", name="Optymalizuj trasę").click()                            # przy obciążonym komputerze front odmówiłby zapisu na starej wersji)
    assert poll(lambda: [k for k, _ in _kinds(s, var)] == ["L", "L", "U", "U"], timeout=30)
    page.get_by_role("button", name="Optymalizuj trasę").click()                            # już najlepsza kolejność: komunikat, bez zmian
    page.get_by_text(re.compile("już najlepsza")).wait_for()


def test_optimize_route_from_the_row_menu(make_stack, page):
    s = make_stack()
    var = s.fleet()[0]["variant_id"]
    _open(page, s)
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name=re.compile("Optymalizuj trasę")).click()
    assert poll(lambda: [k for k, _ in _kinds(s, var)] == ["L", "L", "U", "U"])


def test_find_a_load_for_the_route_and_add_it_in_the_best_place(make_stack, page):
    from ltl.storage import Store
    s = make_stack()
    base = dict(client="Klient", start_country="DE", end_country="GB", ldm=2.0, weight_t=3.0, load_date="2026-11-26", unload_date="2026-12-01",
                price_kind="oferta", price_note="", price_rule="")
    Store(s.db).save_pool("Domyślny", pd.DataFrame([
        dict(base, id="D1", start_postal="22111", end_postal="BS43 3FG", start_lat=53.45, start_lon=10.05, end_lat=51.45, end_lon=-2.65, price_eur=700.0, price_used_eur=700.0),
        dict(base, id="D2", start_postal="22112", end_postal="X", start_lat=40.4, start_lon=-3.7, end_lat=38.7, end_lon=-9.1, price_eur=900.0, price_used_eur=900.0, end_country="PT")]))
    n0 = len(s.fleet()[0]["children"])
    _open(page, s)
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name="Znajdź doładunek do tej trasy").click()
    dialog = page.get_by_role("dialog", name=re.compile("Znajdź doładunek"))
    dialog.wait_for()
    dialog.locator("tbody tr").first.wait_for(timeout=30000)
    assert dialog.locator("tbody tr").count() == 1 and "D1" in dialog.locator("tbody tr").first.inner_text()     # D2 (Madryt -> Lizbona) odpada: za duży objazd
    assert re.search(r"\+\d+ €", dialog.locator("tbody tr").first.inner_text())                              # zysk dodatkowy po prawdziwej trasie
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")                                                                         # Esc zamyka okno
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name="Znajdź doładunek do tej trasy").click()
    dialog.locator("tbody tr").first.wait_for(timeout=30000)
    dialog.get_by_role("button", name=re.compile("Dodaj D1")).click()
    assert poll(lambda: len(s.fleet()[0]["children"]) == n0 + 1)
    stops = _kinds(s, s.fleet()[0]["variant_id"])
    assert stops.index(("L", "D1")) < stops.index(("U", "D1"))                                              # załadunek przed rozładunkiem, w wyliczonym miejscu trasy
    page.get_by_role("button", name="Cofnij").last.click()
    assert poll(lambda: len(s.fleet()[0]["children"]) == n0)


def test_costs_dialog_changes_rates_and_recalculates_routes(make_stack, page):
    s = make_stack()
    cost0 = s.fleet()[0]["row"]["Koszt razem (€)"]
    _open(page, s)
    page.get_by_role("button", name=re.compile("Koszty…")).click()
    dialog = page.get_by_role("dialog", name="Koszty i czas")
    dialog.get_by_label("Koszt dnia pracy").wait_for()                                                         # ustawienia wczytane
    assert "wspólne" in dialog.inner_text() and "Cena paliwa" in dialog.inner_text() and "Koszt dnia pracy" in dialog.inner_text() and "Czas pracy i terminy" in dialog.inner_text()
    dialog.get_by_label("Koszt dnia pracy").fill("450")
    assert poll(lambda: s.api("/api/sim/settings")["values"]["s_day"] == 450.0)
    assert poll(lambda: s.fleet()[0]["row"]["Koszt razem (€)"] > cost0 + 100, timeout=20)                    # trasy przeliczone po zapisie
    dialog.get_by_text("Zapisano - trasy przeliczone").wait_for()
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")


def test_calculator_table_edits_ldm_weight_km_dates_and_places_with_autosave_and_undo(make_stack, page):
    s = make_stack()
    _open(page, s)
    child = page.locator("tr:has-text('z oferty T1')")
    var = s.fleet()[0]["variant_id"]
    cells = lambda: child.locator("td")
    # LDM i waga (kolumna „Ładunek”, 9), km (kolumna „Dystans”, 8): zapis po Enter, wartości i sumy trasy od razu w tabeli
    cells().nth(9).locator(".editable").first.click()
    page.locator(".cell-input").fill("9")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["LDM"] == 9 and s.fleet()[0]["row"]["LDM"] == 14)
    cells().nth(9).locator(".editable").nth(1).click()
    page.locator(".cell-input").fill("12.5")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["Waga (t)"] == 12.5)
    cells().nth(8).locator(".editable").first.click()
    page.locator(".cell-input").fill("1234")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["Km"] == 1234)
    # data załadunku
    cells().nth(2).locator(".editable").first.click()
    page.locator(".cell-input").fill("2026-11-27")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["Start/Załadunek"] == "27.11.2026")
    # miejsce załadunku: okienko z krajem, kodem i miejscowością; zmiana kodu ustala położenie od nowa i przelicza trasę
    km_before = s.fleet()[0]["row"]["Km"]
    cells().nth(1).locator(".place-edit").first.click()
    pop = page.get_by_role("menu", name=re.compile("Zmień Skąd"))
    pop.wait_for()
    pop.get_by_label("Kod pocztowy").fill("80331")
    pop.get_by_label("Miejscowość").fill("Monachium")
    pop.get_by_role("button", name="Zapisz").click()
    assert poll(lambda: "Monachium" in s.fleet()[0]["children"][0]["Skąd"])
    assert poll(lambda: s.fleet()[0]["row"]["Km"] != km_before)                                              # trasa przeliczona od nowa
    assert s.api(f"/api/variants/{var}")["orders"][0]["start_postal"] == "80331"
    # Cofnij przywraca poprzednie dane zlecenia (kod i miejscowość)
    page.get_by_role("button", name="Cofnij").last.click()
    assert poll(lambda: "Hamburg" in s.fleet()[0]["children"][0]["Skąd"])
    # Esc w okienku miejsca zamyka je bez zapisu; błędny kraj nie pozwala zapisać
    cells().nth(1).locator(".place-edit").nth(1).click()
    pop2 = page.get_by_role("menu", name=re.compile("Zmień Dokąd"))
    pop2.get_by_label("Kraj").fill("X")
    assert pop2.get_by_role("button", name="Zapisz").is_disabled()
    page.keyboard.press("Escape")
    pop2.wait_for(state="hidden")


def _send(s, method, path, body):
    req = urllib.request.Request(s.api_url + path, data=json.dumps(body).encode(), method=method, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def test_simulator_edits_places_in_the_orders_table_with_autosave_and_recalculation(make_stack, page):
    s = make_stack()
    _send(s, "PUT", "/api/sim/settings", {"values": {"opt_online": False, "s_win": False, "s_estratio": 0.0}})
    base = {"source": "Timocom", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "Do negocjacji", "client": "Klient", "load_type": "LTL",
            "price_eur": None, "ldm": 2.5, "distance_km": 180}
    rows = [{**base, "id": "S1", "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001"},
            {**base, "id": "S2", "start_country": "AT", "start_postal": "1010", "end_country": "IT", "end_postal": "20121"}]
    _send(s, "PUT", "/api/sim/workspace", {"data": {"base": rows, "removed": [], "banned": [], "sources": [], "reparsable": False, "fx": None, "points": [], "startManual": False, "startAt": ""}})
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-grid tbody tr td.strong")
    row = page.locator("tr:has(td.strong:text-is('S1'))")
    row.get_by_role("button", name=re.compile("Zmień: Załadunek S1")).click()
    pop = page.get_by_role("menu", name=re.compile("Zmień Załadunek S1"))
    pop.wait_for()
    pop.get_by_label("Kraj (dwie litery)").fill("pl")
    pop.get_by_label("Kod pocztowy").fill("00-001")
    pop.get_by_label("Miejscowość").fill("Warszawa")
    pop.get_by_role("button", name="Zapisz").click()
    # zapis na serwerze (stan roboczy) i przeliczenie analizy: nowy kraj i kod widać w tabeli
    assert poll(lambda: next(r for r in s.api("/api/sim/workspace")["base"] if r["id"] == "S1")["start_postal"] == "00-001", timeout=15)
    assert next(r for r in s.api("/api/sim/workspace")["base"] if r["id"] == "S1")["start_country"] == "PL"
    assert "Warszawa" in row.locator("td").nth(4).inner_text() and "PL" in row.locator("td").nth(4).inner_text()          # kolumna „Załadunek” (po Nr, Źródle, Typie i Zleceniodawcy)
    row.locator("td").nth(4).get_by_role("button").wait_for()
    page.wait_for_function("!document.body.innerText.includes('przeliczanie…')", timeout=20000)             # obliczenia odświeżone


def test_new_dialogs_have_no_clipped_text_or_horizontal_scroll_at_all_widths(make_stack, browser):
    """Okna „Znajdź doładunek” i „Koszty i czas” oraz okienko miejsca w komórce: bez ucinania tekstu na laptopie, tablecie i telefonie; Esc je zamyka."""
    from ltl.storage import Store
    from tests.e2e.test_layout import OVERFLOW_JS
    s = make_stack()
    Store(s.db).save_pool("Domyślny", pd.DataFrame([dict(
        id="D1", client="Klient z bardzo długą nazwą firmy Sp. z o.o.", start_country="DE", start_postal="22111", end_country="GB", end_postal="BS43 3FG", start_lat=53.45,
        start_lon=10.05, end_lat=51.45, end_lon=-2.65, ldm=2.0, weight_t=3.0, load_date="2026-11-26", unload_date="2026-12-01", price_eur=300.0, price_used_eur=300.0,
        price_kind="szacunek", price_rule="krótka trasa do 300 km · 1–3,9 LDM", price_note="Szacunek wg reguły: opis.")]))
    problems = []
    for w, h in ((1280, 800), (800, 900), (390, 800)):
        ctx = browser.new_context(viewport={"width": w, "height": h})
        ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
        p = ctx.new_page()
        p.goto(s.api_url + "/")
        p.wait_for_selector("tr.row-route")

        def check(name):
            p.wait_for_timeout(350)
            problems.extend(f"{w}px {name}: {x}" for x in p.evaluate(OVERFLOW_JS))
        p.get_by_role("button", name=re.compile("Koszty…")).click()
        p.get_by_role("dialog", name="Koszty i czas").wait_for()
        check("koszty")
        p.keyboard.press("Escape")
        p.get_by_role("dialog", name="Koszty i czas").wait_for(state="hidden")
        p.locator("tr.row-route").first.get_by_title("Więcej").click()
        p.get_by_role("button", name="Znajdź doładunek do tej trasy").click()
        dlg = p.get_by_role("dialog", name=re.compile("Znajdź doładunek"))
        dlg.locator("tbody tr").first.wait_for(timeout=30000)
        check("znajdź doładunek")
        p.keyboard.press("Escape")
        dlg.wait_for(state="hidden")
        if w >= 800:                                         # na telefonie kolumna „Skąd” jest przysłonięta przez przypięte kolumny tabeli (przewija się poziomo)
            p.locator("tr.row-child").first.locator("td").nth(1).locator(".place-edit").first.click()
            p.get_by_role("menu", name=re.compile("Zmień Skąd")).wait_for()
            check("miejsce")
            p.keyboard.press("Escape")
            p.get_by_role("menu", name=re.compile("Zmień Skąd")).wait_for(state="hidden")
        ctx.close()
    assert not problems, "\n".join(problems)
