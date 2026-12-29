"""Parytet Symulatora (PARYTET_SYMULATORA.md): drobne funkcje starego Symulatora, które sprawdzamy w przeglądarce: wczytanie pliku, „Jak to działa”, kolumny „Źródło” i „Typ”,
edycja okien godzinowych i pól szczegółów, „Dalej →”, wielokrotny wybór w historii ofert."""
import re

from ltl.sample import SAMPLE_TEXT
from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example


def _row(s, oid: str) -> dict:
    """Wczytane zlecenie ze stanu roboczego na serwerze (zapisuje się z krótkim opóźnieniem, więc na początku może go jeszcze nie być)."""
    return next((r for r in s.api("/api/sim/workspace").get("base", []) if r["id"] == oid), {})


def test_empty_screen_explains_how_it_works_and_a_file_can_be_loaded(make_stack, page, tmp_path):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-layout")
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_text("Jak to działa").wait_for()                                        # pusty ekran tłumaczy cztery kroki
    assert "Wklej oferty" in page.locator(".how-it-works").inner_text()
    f = tmp_path / "oferty.txt"
    f.write_text(SAMPLE_TEXT, encoding="utf-8")
    page.get_by_label("Pliki z ofertami").set_input_files(str(f))                         # plik zamiast wklejonego tekstu
    page.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()
    page.get_by_role("button", name="Szukaj doładunków").click()
    page.wait_for_selector(".sim-grid tbody tr")
    assert page.locator(".sim-grid tbody tr").count() >= 2
    page.get_by_role("tab", name="1 · Dane").click()
    assert page.get_by_text("oferty.txt").count() >= 1                                      # raport źródeł wymienia plik
    assert page.locator(".how-it-works").count() == 0                                       # z danymi karty „Jak to działa” już nie ma


def test_orders_table_has_source_and_type_and_edits_windows_details_and_next_button(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    heads = [h.inner_text().strip().casefold() for h in page.locator(".sim-grid thead th").all()]
    assert "źródło" in heads and "typ" in heads
    row = page.locator(".sim-grid tbody tr").first
    assert row.locator("td").nth(1).inner_text().strip() in ("Timocom", "Trans.eu", "Ręcznie")      # źródło oferty
    oid = row.locator("td").first.inner_text().split()[0]
    page.get_by_label(f"Typ {oid}").select_option("FTL")                                   # typ da się zmienić (FTL idzie do osobnego rankingu)
    assert poll(lambda: _row(s, oid).get("load_type") == "FTL")
    # szczegóły: okno godzinowe i pola tekstowe są edytowalne
    page.get_by_label("Szczegóły ofert").check()
    win = page.get_by_label(f"Okno załadunku {oid} od")
    win.fill("2026-10-07T06:30")
    win.blur()
    assert poll(lambda: str(_row(s, oid).get("load_from") or "").startswith("2026-10-07T06:30"))
    body = page.get_by_label(f"Nadwozie {oid}")
    body.fill("plandeka")
    body.press("Enter")
    assert poll(lambda: _row(s, oid).get("body") == "plandeka")
    # „Dalej” prowadzi do rankingu
    page.get_by_role("button", name=re.compile("Dalej: najlepsze warianty")).click()
    page.get_by_role("tab", name=re.compile("3 · Warianty"), selected=True).wait_for()


def test_history_filters_allow_several_clients_like_the_streamlit_multiselect(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_text("Historia ofert (").click()
    page.wait_for_selector(".sim-hist tbody tr td.nowrap")
    n_all = page.locator(".sim-hist tbody tr").count()
    page.locator("details.multi", has_text="Wszyscy").first.locator("summary").click()
    boxes = page.locator("details.multi[open] .multi-list input[type=checkbox]")
    assert boxes.count() >= 3
    boxes.nth(0).check()
    boxes.nth(1).check()                                                                    # dwóch zleceniodawców naraz (dawniej tylko jeden)
    assert "2 wybranych" in page.locator("details.multi[open] summary").inner_text()
    page.wait_for_function(f"document.querySelectorAll('.sim-hist tbody tr').length < {n_all}")
    assert page.locator(".sim-hist tbody tr").count() >= 2
