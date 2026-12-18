"""Status zlecenia z listy rozwijanej (Symulator, React): Fix (w realizacji) i Sprawdzone działają od razu - Fix = obowiązkowe w rankingu bez „Ponów obliczenia”,
Sprawdzone = kolumna i podgląd rankingu „Tylko sprawdzone”; oba statusy przeżywają odświeżenie strony."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_map import open_best_variant
from tests.e2e.test_simulator_steps import until


def ws(s) -> dict:
    return s.api("/api/sim/workspace")


def test_status_dropdown_in_the_orders_table_and_in_the_variant_editor(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="2 · Zlecenia").click()
    sel = page.get_by_label("Status T3", exact=True)
    assert sel.input_value() == ""
    sel.select_option("checked")
    assert poll(lambda: ws(s).get("checked") == ["T3"], timeout=20)
    page.wait_for_selector("tr.st-checked")                                                   # wiersz zaznaczony na zielono
    page.get_by_label("Status T5", exact=True).select_option("fix")                             # Fix działa od razu: zafixowane i użyte w wyszukiwaniu, bez „Ponów obliczenia”
    assert poll(lambda: ws(s).get("fixed") == ["T5"] and ws(s).get("fixedApplied") == ["T5"] and ws(s).get("checked") == ["T3"], timeout=20)
    page.get_by_label("Status T5", exact=True).select_option("checked")                         # jeden status naraz: z Fix na Sprawdzone zwalnia obowiązkowość
    assert poll(lambda: ws(s).get("fixed") == [] and ws(s).get("fixedApplied") == [] and sorted(ws(s).get("checked")) == ["T3", "T5"], timeout=20)

    # ranking: kolumna „Sprawdzone” i podgląd „Tylko sprawdzone” (warianty złożone wyłącznie ze sprawdzonych zleceń)
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert page.locator(".ranking thead th", has_text=re.compile("Sprawdzone", re.I)).count() == 1
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".variant-editor tbody tr")
    ids = [r.locator("td").nth(2).inner_text().strip() for r in page.locator(".variant-editor tbody tr").all()]
    for i in ids:                                                                              # cały najlepszy wariant jako sprawdzony
        page.get_by_label(f"Status {i}", exact=True).select_option("checked")
    assert poll(lambda: set(ids) <= set(ws(s).get("checked")), timeout=20)
    page.get_by_role("radio", name="Tylko sprawdzone").click()
    assert until(page, lambda: page.locator(".ranking tbody tr").count() >= 1, 60)
    only = [r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all()]
    trusted = set(ws(s).get("checked"))
    assert all(set(re.findall(r"[A-Z]\d+", t)) <= trusted for t in only), (only, trusted)

    # Fix z edytora wariantu: zlecenie wchodzi do każdego wariantu, po odświeżeniu strony statusy zostają
    page.get_by_role("radio", name="Zysk z szacunkami").click()
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".variant-editor tbody tr")
    first = page.locator(".variant-editor tbody tr").first.locator("td").nth(2).inner_text().strip()
    page.get_by_label(f"Status {first}", exact=True).select_option("fix")
    assert poll(lambda: ws(s).get("fixedApplied") == [first], timeout=20)
    assert until(page, lambda: page.locator(".ranking tbody tr").count() > 0 and all(first in r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all()), 60)
    page.reload()
    page.wait_for_selector(".sim-layout")
    assert poll(lambda: ws(s).get("fixedApplied") == [first] and set(ids) - {first} <= set(ws(s).get("checked")), timeout=20)
    page.get_by_role("tab", name="2 · Zlecenia").click()
    assert page.get_by_label(f"Status {first}", exact=True).input_value() == "fix"
    other = next(i for i in ids if i != first)
    assert page.get_by_label(f"Status {other}", exact=True).input_value() == "checked"
