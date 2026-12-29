"""Kontrola jakości danych ofert (zamieniona waga i LDM, rozładunek przed załadunkiem) oraz podgląd rankingu „bez szacunków” - w przeglądarce."""
import os

import pandas as pd

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example

RED_BG = "rgb(253, 236, 236)"            # #fdecec: jasna czerwień ostrzeżeń


def test_simulator_marks_swapped_weight_ldm_and_unload_before_load_but_keeps_the_offers(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-layout")
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()
    page.get_by_placeholder("Wklej tutaj skopiowane oferty").fill(
        "DE 20095 Hamburg\tFR 75001 Paris\t12.12\t10.12\t13,60\t24,00\t1050 km\t1 400 EUR\tFirma X\n"          # Timocom: LDM 24 / waga 13,6 oraz rozładunek 2 dni przed załadunkiem
        "DE 10115 Berlin\tFR 77140 Nemours\t10.12\t12.12\t5,00\t3,50\t950 km\t1 200 EUR\tFirma Y\n")
    page.get_by_role("button", name="Szukaj doładunków").click()
    page.wait_for_selector(".sim-grid tbody tr")
    x = page.locator(".sim-grid tbody tr").filter(has=page.locator("td.strong", has_text="T1"))      # pierwsza wklejona oferta (zamieniona waga/LDM, rozładunek przed załadunkiem)
    y = page.locator(".sim-grid tbody tr").filter(has=page.locator("td.strong", has_text="T2"))
    # obie oferty zostają w wyszukiwaniu (nie są wykluczone), ostrzeżenia tylko przy pierwszej
    assert x.count() == 1 and y.count() == 1 and "w wyszukiwaniu" in x.inner_text() and "w wyszukiwaniu" in y.inner_text()
    assert x.locator("td.warn-cell").count() == 1 and x.locator("td.heavy-cell").count() == 2 and y.locator("td.warn-cell, td.heavy-cell").count() == 0
    assert x.locator("td.warn-cell").evaluate("e => getComputedStyle(e).backgroundColor") == RED_BG
    assert "przed datą załadunku" in (x.locator("td.warn-cell").get_attribute("title") or "")
    assert "zamienione miejscami" in (x.locator("td.heavy-cell").first.get_attribute("title") or "")
    assert x.locator("input[aria-label^='Waga']").input_value() == "24" and x.locator("input[aria-label^='LDM']").input_value() in ("13.6", "13,6")
    page.locator(".notes-help > summary").click()                                    # opisy znaczników są zwinięte, żeby nie spychały tabeli
    page.get_by_text("datę rozładunku przed datą załadunku").first.wait_for()
    page.get_by_text("zamienioną wagę i LDM").first.wait_for()
    # to samo trafia do Kalkulatora (pula zleceń z wyszukiwania)
    pool = {o["id"]: o for o in s.api("/api/pool")["orders"]}
    assert pool["T1"]["swapped"] is True and pool["T1"]["date_issue"] is True and pool["T2"]["date_issue"] is False
    assert (pool["T1"]["weight_t"], pool["T1"]["ldm"]) == (24.0, 13.6)


def test_offers_table_in_the_calculator_marks_quality_problems(make_stack, page):
    from ltl.storage import Store
    s = make_stack()
    base = dict(client="Klient", start_country="DE", start_postal="20095", end_country="FR", end_postal="75001", ldm=3.0, weight_t=4.0, start_lat=53.5, start_lon=10.0,
                end_lat=48.8, end_lon=2.3, load_date="2026-12-10", unload_date="2026-12-12", price_eur=900.0, price_used_eur=900.0, distance_est_km=1000)
    rows = [dict(base, id="P1"), dict(base, id="P2", unload_date="2026-12-08", start_postal="20099"),                      # rozładunek przed załadunkiem
            dict(base, id="P3", ldm=13.6, weight_t=24.0, start_postal="20111", swapped=True)]                               # waga i LDM zamienione przy wczytaniu
    Store(s.db).save_pool("Domyślny", pd.DataFrame(rows))
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    row = lambda oid: page.locator(".offers-grid tbody tr").filter(has_text=oid)
    assert row("P2").locator("td.warn-cell").count() == 1 and row("P1").locator("td.warn-cell").count() == 0
    assert "przed datą załadunku" in (row("P2").locator("td.warn-cell").get_attribute("title") or "")
    assert row("P2").locator("td.warn-cell").evaluate("e => getComputedStyle(e).backgroundColor") == RED_BG
    assert row("P3").locator("td.heavy-cell").count() == 2 and row("P1").locator("td.heavy-cell").count() == 0
    assert "zamienione" in (row("P3").locator("td.heavy-cell").first.get_attribute("title") or "").lower()
    page.get_by_text("rozładunek przed załadunkiem").first.wait_for()
    assert row("P2").get_by_role("button", name="Dodaj").count() == 1                      # zlecenia nie są wykluczone: można je dodać
    # poprawa daty w tabeli zdejmuje ostrzeżenie
    row("P2").locator("td.warn-cell .editable").nth(1).click()
    page.get_by_label("Data rozładunku, zlecenie P2").fill("2026-12-12")
    page.get_by_label("Data rozładunku, zlecenie P2").press("Enter")
    assert poll(lambda: next(r for r in s.api("/api/pool")["orders"] if r["id"] == "P2")["date_issue"] is False)
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr')[1].querySelectorAll('td.warn-cell').length === 0")


def test_ranking_preview_switch_changes_only_the_view(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    seg = page.get_by_role("radiogroup", name="Podgląd rankingu")
    assert seg.get_by_role("radio", name="Zysk z szacunkami").get_attribute("aria-checked") == "true"
    default_rows = page.locator(".ranking tbody tr").count()
    default_first = page.locator(".ranking tbody tr").first.inner_text()
    seg.get_by_role("radio", name="Zysk bez szacunków").click()
    page.get_by_text("Podgląd: kolejność wg zysku po odjęciu przychodu z cen szacunkowych").wait_for()
    assert page.locator(".ranking tbody tr").count() >= default_rows                         # wszystkie sprawdzone na drogach (więcej niż w głównej tabeli albo tyle samo)
    seg.get_by_role("radio", name="Tylko ceny z ofert").click()
    page.get_by_text("tylko warianty bez cen szacunkowych").wait_for()
    assert page.locator(".ranking tbody tr .badge.est").count() == 0                         # żaden wiersz nie ma ceny szacunkowej
    seg.get_by_role("radio", name="Zysk z szacunkami").click()
    page.wait_for_selector("text=Podgląd:", state="detached")
    assert page.locator(".ranking tbody tr").count() == default_rows and page.locator(".ranking tbody tr").first.inner_text() == default_first


def test_oversize_cargo_stays_and_is_marked_in_variants(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert page.locator(".badge.oversize, .check-note.oversize").count() == 0
    head = page.locator(".vd-head h3").inner_text()                                        # „Wariant #1: T1 + T4”
    oid = head.split(":")[1].split("+")[0].strip()
    page.get_by_role("tab", name="2 · Zlecenia").click()
    page.get_by_label("Szczegóły ofert").check()
    page.get_by_label(f"Opis oferty {oid}", exact=True).fill("traktor szer 2,9 m")
    page.get_by_label(f"Opis oferty {oid}", exact=True).press("Enter")
    row = page.locator(".sim-grid tbody tr").filter(has=page.locator(".check-note.oversize"))
    row.locator(".check-note.oversize").wait_for()
    assert "szer. 2,9 m" in row.locator(".check-note.oversize").inner_text() and "w wyszukiwaniu" in row.inner_text()     # zostaje, tylko oznaczone
    page.get_by_role("tab", name="3 · Warianty").click()
    badge = page.locator(".ranking tbody tr .badge.oversize").first
    badge.wait_for(timeout=60000)
    assert oid in badge.inner_text()
    badge.click()                                                                          # wiersz z ładunkiem ponadgabarytowym
    page.locator(".check-alert", has_text="szer. 2,9 m").wait_for()
    page.locator("[data-mod=kroki] .badge.oversize").first.wait_for()
    if os.environ.get("E2E_SHOT"):
        page.set_viewport_size({"width": 1500, "height": 1100})
        page.screenshot(path=os.environ["E2E_SHOT"], full_page=True)
