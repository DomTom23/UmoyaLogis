"""Kalkulator w React: lista tras, filtry, edycja w komórkach, listy rozwijane, warianty, szuflada, mapa, kalendarz, widoki, eksport."""
import io

from tests.e2e.conftest import poll

EXPECTED_COLUMNS = ["Nr trasy/zlecenia", "Skąd", "Dokąd", "Dni trasy", "Start/Załadunek", "Koniec/Rozładunek", "Zleceniodawca", "Frachty (€)",
                    "Anulowane", "Dodatkowe wynagrodzenie (€)", "Łącznie (€)", "Dyspozytor", "Kierowca", "Płatność status", "Termin płatności",
                    "Płatność do", "Km", "Stawka €/km", "LDM", "€/LDM", "Waga (t)", "Marża €/km", "Marża łącznie (€)", "Koszt razem (€)",
                    "Koszt dzienny (€)", "Paliwo (€)", "Opłaty drogowe (€)", "Prom/tunel (€)"]


def open_list(page, stack):
    page.goto(stack.api_url + "/")
    page.wait_for_selector("tr.row-route")


def test_list_columns_tree_filter_collapse(make_stack, page):
    s = make_stack()
    open_list(page, s)
    heads = [h.strip() for h in page.locator("tr.h-labels th").all_inner_texts() if h.strip()]
    assert [h.upper() for h in heads] == [c.upper() for c in EXPECTED_COLUMNS]                  # wszystkie 28 kolumn (z „Kierowcą”)
    assert page.locator("tr.row-route").count() == 2 and page.locator("tr.row-child").count() == 3
    page.get_by_title("Zwiń zlecenia").click()
    assert page.locator("tr.row-child").count() == 0
    page.get_by_title("Rozwiń zlecenia").click()
    page.locator("tr.h-filters input").nth(6).fill("knubben")                                    # filtr po zleceniodawcy zostawia trasę z pasującym zleceniem
    page.wait_for_function("document.querySelectorAll('tr.row-child').length === 1")
    assert "Knubben" in page.locator("tr.row-child").first.inner_text()


def test_inline_edits_dropdowns_cancel_and_paid_sections(make_stack, page):
    s = make_stack()
    open_list(page, s)
    page.locator("tr.row-child").nth(1).locator("td").nth(6).locator(".editable").click()
    page.locator(".cell-input").fill("Nowy Klient")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][1]["Zleceniodawca"] == "Nowy Klient")
    page.locator("tr.row-child").nth(1).locator("td").nth(7).locator(".editable").click()
    page.locator(".cell-input").fill("1200")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["row"]["Frachty (€)"] == 2700)                              # suma trasy przelicza się od razu
    # listy rozwijane: status płatności i termin (7, 15, 21, 30, 40, 45, 60 dni)
    row = page.locator("tr.row-child").nth(0)
    assert row.locator("select.cell-select").nth(0).locator("option").all_inner_texts() == ["Nieopłacone", "Opłacone", "Przeterminowane"]
    assert row.locator("select.cell-select").nth(1).locator("option").all_inner_texts() == ["— wybierz —", "7 dni", "15 dni", "21 dni", "30 dni", "40 dni", "45 dni", "60 dni"]
    row.locator("select.cell-select").nth(0).select_option("opłacone")
    row.locator("select.cell-select").nth(1).select_option("45")
    child = poll(lambda: (c := s.fleet()[0]["children"][0])["Płatność status"] == "opłacone" and c["Termin płatności"] == "45 dni" and c)
    assert child and child["Płatność do"] == "15.01.2027"                                        # 01.12.2026 + 45 dni
    # anulowanie: fracht przestaje się liczyć
    page.locator("input.check").nth(0).click()
    assert poll(lambda: s.fleet()[0]["children"][0]["Łącznie (€)"] == 0)
    page.locator("input.check").nth(0).click()
    assert poll(lambda: s.fleet()[0]["children"][0]["Łącznie (€)"] == 1500)
    # Prom/tunel: lista rozwijana rodzaju odcinka
    page.locator("tr.row-route").nth(0).locator(".paid-btn").click()
    page.get_by_role("button", name="Dodaj płatny odcinek").click()
    assert page.locator(".paid-pop select").first.locator("option").all_inner_texts() == ["Prom", "Pociąg", "Tunel", "Inny"]
    page.locator(".paid-pop select").first.select_option("Pociąg")
    page.locator(".paid-pop input").first.fill("Eurotunel")
    page.locator(".paid-pop input[type=number]").fill("180")
    page.get_by_role("button", name="Zapisz", exact=True).click()
    assert poll(lambda: s.fleet()[0]["paid_sections"] == [{"kind": "Pociąg", "name": "Eurotunel", "cost_eur": 180.0}])
    assert s.fleet()[0]["row"]["Prom/tunel (€)"] >= 180


def test_variants_routes_drawer_calendar_map_and_manual_add(make_stack, page):
    s = make_stack()
    open_list(page, s)
    page.get_by_title("Więcej").first.click()
    page.get_by_role("menu", name="Akcje trasy").get_by_text("Nowy wariant (kopia wybranego)").click()
    assert poll(lambda: len(s.fleet()[0]["variants"]) == 2)
    page.get_by_title("Szczegóły trasy").first.click()
    assert "MARŻA ŁĄCZNIE" in page.locator(".drawer").inner_text().upper()
    page.keyboard.press("Escape")
    page.mouse.click(30, 500)
    page.get_by_role("button", name="Kalendarz").click()
    page.wait_for_selector(".bar")
    page.get_by_role("button", name="Mapa").click()
    page.wait_for_selector(".leaflet-container")
    page.get_by_role("button", name="Lista").click()
    page.get_by_role("button", name="Dodaj zlecenie").first.click()
    page.get_by_role("button", name="Ręcznie").click()
    page.get_by_label("Załadunek: kod pocztowy").fill("20095")
    page.get_by_label("Rozładunek: kod pocztowy").fill("00-001")
    page.get_by_label("LDM").fill("3")
    page.get_by_label("Waga (t)").fill("4")
    page.get_by_label("Fracht (€)").fill("900")
    page.get_by_role("button", name="Dodaj zlecenie").last.click()
    assert poll(lambda: "M1" in [c["order_id"] for r in s.fleet() for c in r["children"]])


def test_saved_views_and_exports(make_stack, page, tmp_path):
    from openpyxl import load_workbook
    s = make_stack()
    open_list(page, s)
    # widok: ukryta kolumna i filtr zapisują się i wracają jako domyślne po przeładowaniu
    page.get_by_title("Kolumny", exact=True).click()
    page.locator(".popover label:has-text('Paliwo (€)') input").uncheck()
    page.mouse.click(30, 500)
    page.locator("tr.h-filters input").nth(1).fill("DE")
    page.once("dialog", lambda d: d.accept("Moj widok"))
    page.get_by_role("button", name="Zapisz jako widok…").click()
    assert poll(lambda: [v["name"] for v in s.api("/api/views")] == ["Moj widok"])
    page.get_by_title("Ustaw jako widok startowy (stosowany po wejściu na stronę)").click()
    assert poll(lambda: s.api("/api/views")[0]["is_default"])
    page.reload()
    page.wait_for_selector("tr.row-route")
    assert "PALIWO (€)" not in [h.strip().upper() for h in page.locator("tr.h-labels th").all_inner_texts()]
    assert page.locator("tr.h-filters input").nth(1).input_value() == "DE"
    # eksport do Excela (wszystkie trasy auta) i do CSV (bieżący widok)
    with page.expect_download() as dl:
        page.get_by_role("button", name="Eksport").click()
        page.get_by_text("Excel (.xlsx) - wszystkie trasy auta").click()
    path = tmp_path / "e.xlsx"
    dl.value.save_as(path)
    ws = load_workbook(path)["Trasy i zlecenia"]
    assert [c.value for c in ws[1]] == EXPECTED_COLUMNS and ws.max_row == 2 + 3 + 0 or ws.max_row >= 5
    with page.expect_download() as dl2:
        page.get_by_role("button", name="Eksport").click()
        page.get_by_text("CSV - bieżący widok").click()
    csv = io.open(dl2.value.path(), encoding="utf-8-sig").read().splitlines()
    assert csv[0].split(";")[0] == "Nr trasy/zlecenia" and "Paliwo (€)" not in csv[0]           # CSV respektuje widoczne kolumny
