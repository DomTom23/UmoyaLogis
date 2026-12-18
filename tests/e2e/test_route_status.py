"""Kalkulator: statusy tras (robocze / w trakcie / zakończone), lista wariantów trasy roboczej, archiwum zakończonych tras i wysyłka wariantu z Symulatora."""
import io
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example

ACTIVE_BG, DONE_BG, DRAFT_BG = "rgb(225, 243, 231)", "rgb(207, 228, 214)", "rgb(255, 255, 255)"          # tło komórek wiersza trasy w każdej sekcji


def open_list(page, s):
    page.set_viewport_size({"width": 1650, "height": 1500})
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")


def bg(loc):
    return loc.locator("td").nth(3).evaluate("e => getComputedStyle(e).backgroundColor")             # tło ma komórka (wiersz jest przezroczysty)


def test_three_sections_start_finish_pay_and_resume(make_stack, page):
    s = make_stack()
    open_list(page, s)
    heads = page.locator("tbody.sec-head .sec-title").all_inner_texts()
    assert heads == ["Robocze", "W trakcie", "Zakończone"]                                         # od góry: robocze, w trakcie, zakończone
    assert "2" in page.locator("tbody.sec-head.st-draft .sec-count").inner_text()
    assert bg(page.locator("tbody.sec-body.st-draft tr.row-route").first) == DRAFT_BG               # robocze: biała tabela jak dotąd
    first, second = s.fleet()[0], s.fleet()[1]
    # rozpoczęcie (jeden wariant: od razu, z „Cofnij”): trasa przechodzi do „W trakcie” i dostaje jasną zieleń
    page.locator("tr.row-route").first.get_by_title(re.compile("Rozpocznij trasę")).click()
    assert poll(lambda: [r["status"] for r in s.fleet()] == ["draft", "active"] or [r["route_id"] for r in s.fleet() if r["status"] == "active"] == [first["route_id"]])
    active_row = page.locator("tbody.sec-body.st-active tr.row-route")
    active_row.wait_for()
    assert active_row.count() == 1 and first["code"] in active_row.inner_text() and bg(active_row) == ACTIVE_BG
    assert bg(page.locator("tbody.sec-body.st-active tr.row-child").first) != DRAFT_BG               # zlecenia trasy w trakcie też są zielone (jaśniej)
    assert page.locator("tbody.sec-body.st-draft tr.row-route").count() == 1
    # zlecenie trasy w trakcie nadal edytowalne
    active_row.get_by_title("Więcej").click()
    page.get_by_role("button", name="Cofnij do roboczych").wait_for()
    page.keyboard.press("Escape")
    # zakończenie: okno z potwierdzeniem zamrożenia liczb, potem trasa ląduje w „Zakończone” (zwiniętym domyślnie)
    active_row.get_by_title(re.compile("Zakończ trasę")).click()
    dialog = page.get_by_role("dialog", name="Zakończ trasę")
    dialog.wait_for()
    assert "zamrożone" in dialog.inner_text() and first["code"] in dialog.inner_text()
    dialog.get_by_role("button", name="Zakończ trasę").click()
    assert poll(lambda: len(s.api("/api/vehicles/1/done?scope=group")["routes"]) == 1)
    assert [r["route_id"] for r in s.fleet()] == [second["route_id"]]
    page.wait_for_selector("tbody.sec-body.st-done", state="detached")                              # sekcja zakończonych jest zwinięta
    page.wait_for_function("() => (document.querySelector('tbody.sec-head.st-done .sec-count')?.innerText || '').includes('1')", timeout=15000)      # licznik czeka na odświeżenie listy zakończonych
    page.get_by_label("Szukaj w trasach i zleceniach").fill("Knubben")                              # wyszukiwanie otwiera same sekcje z wynikami, także zwiniętą „Zakończone”
    page.wait_for_selector("tbody.sec-body.st-done tr.row-route")
    page.get_by_label("Szukaj w trasach i zleceniach").fill("")
    page.wait_for_selector("tbody.sec-body.st-done", state="detached")
    page.get_by_role("button", name="Rozwiń sekcję Zakończone").click()
    done_row = page.locator("tbody.sec-body.st-done tr.row-route")
    done_row.wait_for()
    assert bg(done_row) == DONE_BG and bg(done_row) != bg(page.locator("tbody.sec-body.st-draft tr.row-route").first)      # ciemniejsza zieleń niż w trakcie
    page.get_by_role("button", name=re.compile("Rozwiń zlecenia trasy")).first.click()
    kid = page.locator("tbody.sec-body.st-done tr.row-child").first
    kid.wait_for()
    assert kid.locator(".editable").count() == 1 and kid.locator("select.cell-select").count() == 2    # zamrożone: edytujesz tylko dyspozytora i płatności
    kid.locator("select.cell-select").nth(0).select_option("opłacone")
    assert poll(lambda: s.api("/api/vehicles/1/done?scope=group")["routes"][0]["children"][0]["Płatność status"] == "opłacone")
    arc = s.api("/api/archive?scope=group&orders=true")
    assert arc["routes"][0]["code"] == first["code"] and arc["orders"][0]["pay_status"] == "opłacone"       # zmiana płatności zapisała się też w archiwum
    # wznowienie: z powrotem „W trakcie”, archiwum puste
    done_row.get_by_title(re.compile("Wznów trasę")).click()
    assert poll(lambda: len(s.api("/api/vehicles/1/done?scope=group")["routes"]) == 0)
    assert s.api("/api/archive?scope=group")["routes"] == []
    assert poll(lambda: sorted(r["status"] for r in s.fleet()) == ["active", "draft"])


def test_variants_list_rename_compare_choose_and_start_with_variant_choice(make_stack, page):
    s = make_stack()
    open_list(page, s)
    first = s.fleet()[0]
    vhead = page.locator("tr.row-vhead").first
    assert "Warianty trasy" in vhead.inner_text()
    assert vhead.get_by_role("button", name="Porównaj warianty").is_disabled()                       # jeden wariant: nie ma czego porównywać
    assert page.locator("tr.row-variant").count() == 2                                             # po jednym wariancie w każdej z dwóch ttras
    vhead.get_by_role("button", name="Nowy wariant (kopia wybranego)").click()
    assert poll(lambda: len(s.fleet()[0]["variants"]) == 2)
    v2 = [v for v in s.fleet()[0]["variants"] if not v["active"]][0]["id"]
    page.wait_for_function("document.querySelectorAll('tr.row-variant').length === 3")
    assert page.locator("tr.row-vhead").first.get_by_role("button", name="Porównaj warianty").is_enabled()          # przycisk od razu pod trasą
    # nazwa wariantu edytowana w tabeli
    page.get_by_role("button", name=re.compile("Nazwa wariantu: Wariant 2")).click()
    page.get_by_label("Nazwa wariantu", exact=True).fill("Przez Wiedeń")
    page.keyboard.press("Enter")
    assert poll(lambda: [v["label"] for v in s.fleet()[0]["variants"]] == ["Wariant 1", "Przez Wiedeń"])
    # inne warianty liczą się osobno (kopia ma te same zlecenia, więc ma te same liczby co wybrany)
    row = page.locator("tr.row-variant").filter(has_text="Przez Wiedeń")
    assert poll(lambda: "liczenie" not in row.inner_text())
    # porównanie i wybór wariantu (⭐)
    page.locator("tr.row-vhead").first.get_by_role("button", name="Porównaj warianty").click()
    page.wait_for_selector(".cmp-table")
    page.get_by_role("button", name="Wybierz wariant").last.click()
    assert poll(lambda: s.fleet()[0]["active_variant_id"] == v2)
    page.wait_for_selector("button[aria-label='Wariant Przez Wiedeń jest wybrany']")
    # rozpoczęcie trasy z kilkoma wariantami: okno z wyborem, który jedzie; pozostałe chowają się
    page.locator("tr.row-route").first.get_by_title(re.compile("Rozpocznij trasę")).click()
    dialog = page.get_by_role("dialog", name="Rozpocznij trasę")
    dialog.get_by_label(re.compile("Wariant 1")).check()
    dialog.get_by_role("button", name="Rozpocznij trasę").click()
    assert poll(lambda: s.fleet()[0]["status"] == "active" or any(r["status"] == "active" for r in s.fleet()))
    started = [r for r in s.fleet() if r["status"] == "active"][0]
    assert started["label"] == "Wariant 1" and len(started["variants"]) == 1 and started["variants_hidden"] == 1
    page.wait_for_selector("tbody.sec-body.st-active tr.row-route")
    assert "+1 schowane" in page.locator("tbody.sec-body.st-active tr.row-route").inner_text()
    assert page.locator("tbody.sec-body.st-active tr.row-variant").count() == 0                       # trasa w trakcie pokazuje jeden wariant od razu ze zleceniami


def test_archive_tab_lists_finished_routes_and_exports(make_stack, page, tmp_path):
    from openpyxl import load_workbook
    s = make_stack()
    open_list(page, s)
    code = s.fleet()[0]["code"]
    import json, urllib.request
    req = urllib.request.Request(f"{s.api_url}/api/routes/{s.fleet()[0]['route_id']}/status", method="POST", data=json.dumps({"status": "done"}).encode(),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req)
    page.reload()
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Archiwum i analizy →").click()                                   # link w nagłówku sekcji „Zakończone”
    page.wait_for_selector("table.archive-grid")
    assert code in page.locator("table.archive-grid tbody").inner_text()
    assert page.locator(".archive-kpis .kpi").count() == 4
    page.get_by_role("radio", name="Zlecenia").click()
    page.wait_for_function("document.querySelectorAll('table.archive-grid tbody tr').length === 2")
    page.get_by_label("Szukaj w archiwum").fill("Knubben")
    page.wait_for_function("document.querySelectorAll('table.archive-grid tbody tr').length === 1")
    with page.expect_download() as dl:
        page.get_by_role("button", name="Excel (.xlsx)").click()
    path = tmp_path / "a.xlsx"
    dl.value.save_as(path)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Trasy", "Zlecenia", "Kraje", "Założenia", "Informacje"] and wb["Trasy"].max_row == 2 and wb["Zlecenia"].max_row == 3
    with page.expect_download() as dl2:
        page.get_by_role("button", name="CSV zleceń").click()
    text = io.open(dl2.value.path(), encoding="utf-8-sig").read()
    assert text.splitlines()[0].startswith("Nr trasy;Pojazd;Nr zlecenia") and "Knubben" in text
    page.get_by_label("Zakończone od").fill("2999-01-01")
    page.wait_for_selector("text=Archiwum jest puste")


def test_simulator_sends_variant_as_new_variant_of_an_existing_route(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-layout")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .chain .stop")
    n_routes = len(s.fleet())
    target = s.fleet()[0]
    page.get_by_role("button", name="Wyślij do Kalkulatora").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Dodaj jako").select_option(label=f"Nowy wariant w trasie {target['code']} (1 wariant)")
    dialog.get_by_role("button", name="Wyślij").click()
    assert poll(lambda: len(s.fleet()[0]["variants"]) == 2, timeout=30)
    assert len(s.fleet()) == n_routes                                                                    # nie powstała nowa trasa
    sent = [v for v in s.fleet()[0]["variants"] if not v["active"]][0]
    assert sent["n_orders"] >= 1 and sent["label"].startswith("Wariant ")
