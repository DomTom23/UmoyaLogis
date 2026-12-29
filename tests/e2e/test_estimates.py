"""Ceny szacunkowe (reguła krótkich tras i stawki krajów): wyróżnienie i opis w Symulatorze oraz w Kalkulatorze."""
import json
import re
import urllib.request

import pandas as pd

from tests.e2e.conftest import poll


def _send(s, method: str, path: str, body: dict):
    req = urllib.request.Request(s.api_url + path, data=json.dumps(body).encode(), method=method, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def _rows():
    """Cztery oferty z różnych krajów (kody bez bazy dają środek kraju: różne kraje = różne punkty, więc nie są duplikatami)."""
    base = {"source": "Timocom", "weight_t": 3.0, "load_date": "2026-12-10", "unload_date": "2026-12-12", "status": "Do negocjacji", "price_eur": None, "client": "Klient", "load_type": "LTL"}
    return [{**base, "id": "S1", "ldm": 2.5, "distance_km": 180, "start_country": "DE", "start_postal": "10115", "end_country": "FR", "end_postal": "75001"},
            {**base, "id": "S2", "ldm": 5.0, "distance_km": 250, "start_country": "AT", "start_postal": "1010", "end_country": "IT", "end_postal": "20121"},
            {**base, "id": "L1", "ldm": 5.0, "distance_km": 900, "start_country": "CZ", "start_postal": "11000", "end_country": "SK", "end_postal": "81101"},
            {**base, "id": "P1", "ldm": 6.0, "price_eur": 1500.0, "distance_km": 1050, "status": "OK", "start_country": "NL", "start_postal": "1011", "end_country": "BE", "end_postal": "1000"}]


def test_simulator_marks_and_describes_estimated_prices_and_follows_settings(make_stack, page):
    s = make_stack()
    _send(s, "PUT", "/api/sim/settings", {"values": {"opt_online": False, "s_win": False, "s_estratio": 0.0, "s_detour": 1000}})
    _send(s, "PUT", "/api/sim/workspace", {"data": {"base": _rows(), "removed": [], "banned": [], "sources": [], "reparsable": False, "fx": None,
                                                    "points": [], "startManual": False, "startAt": ""}})
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-grid tbody tr td.strong")
    page.locator(".notes-help > summary").click()
    legend = page.locator(".alert.est").first
    legend.wait_for()
    txt = legend.inner_text()
    assert "Ceny szacunkowe" in txt and "krótka trasa do 300 km · 1–3,9 LDM - 1 oferta" in txt and "krótka trasa do 300 km · 4–11,9 LDM - 1 oferta" in txt and "Europa - 1 oferta" in txt
    cell = lambda oid: page.locator(f"tr:has(td.strong:text-is('{oid}')) td.est-cell")
    s1 = cell("S1")
    assert "~300" in s1.inner_text() and "szac." in s1.inner_text() and "krótka trasa do 300 km · 1–3,9 LDM" in s1.inner_text()
    assert "trasa 180 km z oferty" in s1.get_attribute("title") and "stała cena 300 EUR" in s1.get_attribute("title")        # pełny opis po najechaniu
    assert "~500" in cell("S2").inner_text() and "~1" in cell("L1").inner_text() and "Europa" in cell("L1").inner_text()
    assert page.locator("tr:has(td.strong:text-is('P1')) td.est-cell").count() == 0                                            # cena z oferty bez wyróżnienia
    # ranking: wariant z szacunkami ma odznakę w przychodzie, a szczegóły - listę z opisami i udziałem w przychodzie
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert page.locator(".ranking td.est-cell .badge.est").count() >= 1
    page.locator(".ranking tbody tr").first.click()
    detail = page.locator(".sim-detail .alert.est")
    detail.wait_for()
    assert "W przychodzie są ceny szacunkowe" in detail.inner_text() and "przychodu" in detail.inner_text() and "krótka trasa do 300 km" in detail.inner_text()
    # zmiana limitu w ustawieniach przelicza wszystko: S1 (180 km) nie jest już krótką trasą, więc dostaje stawkę kraju
    page.get_by_role("tab", name=re.compile("2 · Zlecenia")).click()
    page.get_by_role("button", name="Koszty i ceny").click()
    page.get_by_label("Krótka trasa: do").fill("100")
    assert poll(lambda: "Europa" in cell("S1").inner_text(), timeout=20)
    assert "krótka trasa" not in cell("S1").inner_text()


def test_workspace_calculator_keeps_estimate_mark_from_pool_to_route_table(make_stack, page):
    from ltl.storage import Store
    s = make_stack()
    note = "Szacunek wg reguły „krótka trasa do 300 km”: trasa 180 km z oferty (limit 300 km), 2,5 LDM (przedział 1–3,9 LDM) → stała cena 300 EUR."
    base = dict(client="Klient", start_postal="20095", end_postal="75001", start_country="DE", end_country="FR", ldm=3.0, weight_t=4.0, start_lat=53.5,
                start_lon=10.0, end_lat=48.8, end_lon=2.3, load_date="2026-12-10", unload_date="2026-12-12", distance_est_km=180)
    Store(s.db).save_pool("Domyślny", pd.DataFrame([
        dict(base, id="E1", price_eur=300.0, price_used_eur=300.0, price_kind="szacunek", price_note=note, price_rule="krótka trasa do 300 km · 1–3,9 LDM"),
        dict(base, id="E2", price_eur=900.0, price_used_eur=900.0, price_kind="oferta", price_note="", price_rule="")]))
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    page.locator(".offers-notes > summary").click()
    assert "1 zleceń ma cenę szacunkową" in page.locator(".alert.est").inner_text() or "1 zleceń" in page.locator(".alert.est").inner_text()
    row = page.locator(".offers-grid tbody tr").filter(has_text="E1")
    assert "~300" in row.locator("td.est-cell").inner_text() and "szac." in row.inner_text()
    assert "stała cena 300 EUR" in row.locator("td.est-cell").get_attribute("title")
    assert page.locator(".offers-grid tbody tr").filter(has_text="E2").locator("td.est-cell").count() == 0
    n = len(s.fleet()[-1]["children"])
    row.get_by_role("button", name="Dodaj").click()
    assert poll(lambda: len(s.fleet()[-1]["children"]) == n + 1)
    kid = s.fleet()[-1]["children"][-1]
    assert kid["order_id"] == "E1" and kid["price_estimated"] is True
    page.get_by_role("button", name="Lista").click()
    page.wait_for_selector(".est-fracht")
    est = page.locator("tr:has-text('z oferty E1') .est-fracht")
    est.wait_for()
    assert "~300,00" in est.inner_text() and "szac." in est.inner_text() and "stała cena 300 EUR" in est.get_attribute("title")
    assert page.locator("tr.row-route .est-fracht").count() >= 1 and "E1 ~300" in page.locator("tr.row-route .est-fracht").last.get_attribute("title")   # trasa też to sygnalizuje
    # ręczna zmiana ceny zdejmuje oznaczenie
    page.locator("tr:has-text('z oferty E1') .editable").filter(has_text="300").first.click()
    page.locator(".cell-input").fill("420")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[-1]["children"][-1]["price_estimated"] is False)
    page.wait_for_function("document.querySelectorAll('tr.row-route .est-fracht').length === 0 || !document.querySelector('tr:has(td) .est-fracht')")
