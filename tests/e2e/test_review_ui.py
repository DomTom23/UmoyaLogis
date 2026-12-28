"""Poprawki z przeglądu interfejsu: powody wykluczeń jako filtry tabeli, zwijane ustawienia, mapa o wysokości kolumny obok, ranking i zlecenia na telefonie."""
import re

from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_map import open_best_variant


def test_reasons_of_exclusion_filter_the_orders_table(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    notes = page.locator(".order-notes")
    notes.wait_for()
    rows = page.locator(".sim-grid tbody tr")
    before = rows.count()
    chip = notes.locator(".chip").first
    n = int(re.search(r"(\d+)\s*$", chip.inner_text()).group(1))
    chip.click()                                                      # klik w powód: w tabeli zostają tylko te oferty, a licznik na przycisku się zgadza
    page.locator(".focus-note").wait_for()
    page.wait_for_function("n => document.querySelectorAll('.sim-grid tbody tr').length === n", arg=n)
    chip.click()                                                      # drugi klik wraca do wszystkich
    page.wait_for_function("n => document.querySelectorAll('.sim-grid tbody tr').length === n", arg=before)
    assert page.locator(".focus-note").count() == 0


def test_settings_can_be_hidden_and_the_map_fills_its_column(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_selector(".steps tbody tr")
    size = lambda sel: page.locator(sel).first.evaluate("e => { const r = e.getBoundingClientRect(); return [r.width, r.height, r.bottom]; }")
    # mapa sięga dołu kolumny ze wskaźnikami, ale razem z opisem i przyciskami nie jest wyższa niż okno (900 - 90 px)
    body = size("[data-mod=mapa] .vm-body")
    assert abs(size("[data-mod=mapa]")[2] - size(".vd-side")[2]) < 3 and body[1] <= 811
    assert size(".sim-map")[1] > 500 and (size("[data-mod=mapa]")[2] - body[2] < 3 or body[1] > 805)
    fits = "s => { const p = document.querySelector(s).closest('.table-scroll, .detail-scroll') || document.querySelector(s).parentElement; return p.scrollWidth <= p.clientWidth + 1; }"
    assert page.evaluate(fits, "table.ranking") and page.evaluate(fits, "table.steps")
    narrow = size(".sim-map")[0]
    page.get_by_role("button", name="Ukryj ustawienia").click()
    page.wait_for_function("w => document.querySelector('.sim-map').getBoundingClientRect().width > w + 80", arg=narrow)
    page.reload()                                                     # wybór jest pamiętany
    page.get_by_role("button", name="Pokaż ustawienia").wait_for()
    page.get_by_role("button", name="Pokaż ustawienia").click()
    page.get_by_role("button", name="Ukryj ustawienia").wait_for()


def test_ranking_and_orders_are_readable_on_a_phone(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.set_viewport_size({"width": 390, "height": 844})
    # ranking: karty z podpisanymi wartościami, wszystko w szerokości ekranu
    row = page.locator(".ranking tbody tr").first
    assert row.evaluate("e => getComputedStyle(e).display") == "grid"
    labels = row.locator("td").evaluate_all("tds => tds.filter(t => t.offsetWidth).map(t => t.dataset.label.toLowerCase())")
    assert {"zlecenia", "zysk", "przychód", "km", "dni"} <= set(labels)
    assert row.locator("td").evaluate_all("tds => tds.filter(t => t.offsetWidth).every(t => t.getBoundingClientRect().right <= 390)")
    # zlecenia: zwykła tabela z nagłówkami, przewijana w bok (nie karty bez podpisów)
    page.get_by_role("tab", name=re.compile("2 · Zlecenia")).click()
    page.wait_for_selector(".sim-grid tbody tr")
    assert page.locator(".sim-grid tbody tr").first.evaluate("e => getComputedStyle(e).display") == "table-row" and page.locator(".sim-grid thead").first.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
