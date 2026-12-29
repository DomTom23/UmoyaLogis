"""Ciężkie oferty (zaznaczone jasną czerwienią, nie wykluczone), kolor kolumny zysku w wariantach i edycja zleceń bezpośrednio w tabeli „Zlecenia z wyszukiwania”."""
import pandas as pd

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example

RED_BG = "rgb(253, 236, 236)"            # #fdecec: jasna czerwień ciężkiej oferty i ujemnego zysku


def seed_pool_with_heavy(s):
    from ltl.storage import Store
    base = dict(client="Klient", start_country="DE", start_postal="20095", end_country="FR", end_postal="75001", ldm=3.0, weight_t=4.0, start_lat=53.5, start_lon=10.0,
                end_lat=48.8, end_lon=2.3, load_date="2026-12-10", unload_date="2026-12-12", price_eur=900.0, price_used_eur=900.0, distance_est_km=1000)
    rows = [dict(base, id="P1"), dict(base, id="P2", price_eur=800.0, price_used_eur=800.0, start_postal="20099"),
            dict(base, id="P4", ldm=4.0, weight_t=12.0, start_postal="20111")]                                       # 3 t na 1 LDM: ciężka
    Store(s.db).save_pool("Domyślny", pd.DataFrame(rows))


def pool_row(s, oid):
    return next(r for r in s.api("/api/pool")["orders"] if r["id"] == oid)


def test_offers_table_marks_heavy_orders_and_cells_are_editable(make_stack, page):
    s = make_stack()
    seed_pool_with_heavy(s)
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    row = lambda oid: page.locator(".offers-grid tbody tr").filter(has_text=oid)
    # ciężka oferta: waga i LDM na jasnoczerwonym tle (oferta nie jest wykluczona - jest na liście i da się ją dodać), reszta bez zaznaczenia
    assert row("P4").locator("td.heavy-cell").count() == 2 and row("P1").locator("td.heavy-cell").count() == 0
    assert row("P4").locator("td.heavy-cell").first.evaluate("e => getComputedStyle(e).backgroundColor") == RED_BG
    assert "Ciężki ładunek: 3,00 t na 1 LDM" in (row("P4").locator("td.heavy-cell").first.get_attribute("title") or "")
    page.get_by_text("dużo ton na 1 LDM").first.wait_for()
    assert row("P4").get_by_role("button", name="Dodaj").count() == 1

    # zleceniodawca: klik w komórkę, Enter zapisuje w puli (a więc i w ofertach Symulatora)
    row("P1").locator("td").nth(3).locator(".editable").click()
    page.get_by_label("Zleceniodawca, zlecenie P1").fill("Nowy klient")
    page.get_by_label("Zleceniodawca, zlecenie P1").press("Enter")
    assert poll(lambda: pool_row(s, "P1")["client"] == "Nowy klient")
    page.wait_for_selector("text=poprawka jest też w ofertach Symulatora")
    assert "Nowy klient" in row("P1").locator("td").nth(3).inner_text()

    # waga większa niż wynika z LDM: LDM = waga / 1,75 (14 t -> 8 LDM), komunikat i zaznaczenie ciężkiej oferty
    row("P1").locator("td").nth(8).locator(".editable").click()
    page.get_by_label("Waga, zlecenie P1").fill("14")
    page.get_by_label("Waga, zlecenie P1").press("Enter")
    assert poll(lambda: pool_row(s, "P1")["ldm"] == 8.0 and pool_row(s, "P1")["weight_t"] == 14.0)
    page.wait_for_selector("text=LDM przeliczone z wagi")
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr')[0].querySelectorAll('td.heavy-cell').length >= 0")
    assert row("P1").locator("td.heavy-cell").count() == 2
    assert row("P1").locator("td").nth(7).inner_text().strip() == "8,0"

    # fracht i data: zapis od razu, a cena wpisana w tabeli to cena z oferty
    row("P2").locator("td").nth(9).locator(".editable").click()
    page.get_by_label("Fracht, zlecenie P2").fill("1234")
    page.get_by_label("Fracht, zlecenie P2").press("Enter")
    assert poll(lambda: pool_row(s, "P2")["price_used_eur"] == 1234 and pool_row(s, "P2")["price_kind"] == "oferta")
    row("P2").locator("td").nth(6).locator(".editable").first.click()
    page.get_by_label("Data załadunku, zlecenie P2").fill("2026-12-15")
    page.get_by_label("Data załadunku, zlecenie P2").press("Enter")
    assert poll(lambda: pool_row(s, "P2")["load_date"][:10] == "2026-12-15")

    # zlecenie już dodane do trasy zostaje w liście tylko do odczytu (edytuje się je w tabeli tras)
    row("P2").get_by_role("button", name="Dodaj").click()
    page.wait_for_selector(".offers-grid tr.used:has-text('P2')")
    assert row("P2").locator(".editable").count() == 0 and row("P1").locator(".editable").count() > 0


def test_simulator_marks_heavy_orders_and_profit_column_is_red_only_when_negative(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    # przykład ma tylko pełne naczepy (FTL, ok. 1,76 t/LDM) i lekkie oferty częściowe: nic nie jest zaznaczone
    assert page.locator(".sim-grid td.heavy-cell").count() == 0 and page.locator(".alert.heavy").count() == 0
    # waga T4 poprawiona w tabeli na 8 t przy 3,5 LDM (2,3 t/LDM): oferta jest zaznaczona, LDM przeliczone (8 / 1,75 = 4,57), a oferta nadal w wyszukiwaniu
    weight = page.get_by_label("Waga T4")
    weight.fill("8")
    weight.press("Enter")
    page.get_by_role("button", name="dużo ton na 1 LDM 1").wait_for()
    page.locator(".notes-help > summary").click()
    page.wait_for_selector(".alert.heavy")
    assert "nie są wykluczane" in page.locator(".alert.heavy").inner_text() and "LDM przeliczono" in page.locator(".alert.heavy").inner_text()
    row = page.locator(".sim-grid tbody tr").filter(has=page.get_by_label("Waga T4"))
    assert row.locator("td.heavy-cell").count() == 2
    cell = row.locator("td.heavy-cell").first
    assert cell.evaluate("e => getComputedStyle(e).backgroundColor") == RED_BG and "Ciężki ładunek: 1,75 t na 1 LDM" in (cell.get_attribute("title") or "")
    assert page.get_by_label("LDM T4").input_value() == "4,57" and "z oferty: 3,5" in row.inner_text()
    assert "w wyszukiwaniu" in row.inner_text() and "excluded" not in (row.get_attribute("class") or "")
    # ranking: kolumna zysku ma własny kolor; przy dodatnim zysku nic nie jest czerwone
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert page.locator(".ranking th.profit-col").count() == 1 and page.locator(".ranking td.profit-col").count() >= 1
    first = page.locator(".ranking tbody tr").first
    profit_bg = first.locator("td.profit-col").evaluate("e => getComputedStyle(e).backgroundColor")
    assert profit_bg != first.locator("td").nth(4).evaluate("e => getComputedStyle(e).backgroundColor") and profit_bg != RED_BG
    assert page.locator(".ranking td.profit-col.neg").count() == 0 and page.locator(".ranking td.neg").count() == 0
    assert page.locator(".sim-detail .kpi.profit b.neg").count() == 0
    # dodatni zysk jest zielony (kolumna „Zysk” i „Zysk/dzień”)
    green = first.locator("td.profit-col.pos")
    assert green.count() == 1 and green.evaluate("e => getComputedStyle(e).backgroundColor") in ("rgb(227, 245, 231)", "rgb(196, 232, 205)", "rgb(213, 239, 219)")
    assert green.evaluate("e => getComputedStyle(e).color") == "rgb(21, 128, 61)" and first.locator("td.pos").count() >= 2


def test_all_loss_variants_are_red_in_the_profit_column(make_stack, page):
    from ltl.storage import Store
    s = make_stack()
    Store(s.db).save_global_settings({"s_day": 1000.0, "s_fuel": 4.0, "s_cons": 60.0, "s_toll": 1.0})        # koszty tak wysokie, że wszystkie warianty są stratne
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.wait_for_selector("text=Wszystkie znalezione warianty są stratne")
    n = page.locator(".ranking tbody tr").count()
    assert page.locator(".ranking td.profit-col.neg").count() == n
    red = page.locator(".ranking td.profit-col.neg").first
    assert red.evaluate("e => getComputedStyle(e).backgroundColor") in (RED_BG, "rgb(251, 217, 217)")          # wybrany wiersz ma nieco ciemniejszą czerwień
    assert red.evaluate("e => getComputedStyle(e).color") == "rgb(220, 38, 38)"
    assert page.locator(".sim-detail .kpi.profit.negative b.neg").count() == 1
