"""Ekran startowy (pulpit): trasy w drodze, płatności po terminie i stan aut; klik otwiera trasę; można go wyłączyć jako ekran startowy."""
from tests.e2e.conftest import poll

# pomocniczy skrypt: tylko przy pierwszym wejściu w karcie przywraca domyślny ekran startowy (conftest ustawia testom listę tras)
FIRST_VISIT = "if (!sessionStorage.getItem('e2e_keep_start')) { sessionStorage.setItem('e2e_keep_start','1'); localStorage.removeItem('ltl_start_dashboard'); }"


def test_start_screen_shows_the_road_payments_and_cars(make_stack, browser):
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    ctx.add_init_script(FIRST_VISIT + " localStorage.setItem('ltl_vehicle','1')")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(s.api_url + "/")
    page.wait_for_selector("[data-testid=dashboard]")                                  # pierwsze otwarcie: pulpit
    assert page.locator("h1").inner_text() == "Pulpit" and page.locator("ul[aria-label=Auta] li").count() >= 1
    page.get_by_role("button", name="Lista").click()
    page.wait_for_selector("tr.row-route")
    page.locator("tr.row-route").first.locator("button.status-act").click()            # ▶ rozpocznij trasę
    dialog = page.get_by_role("dialog")
    if dialog.count():
        dialog.get_by_role("button", name="Rozpocznij").click()
    assert poll(lambda: any(r["status"] == "active" for r in s.fleet()))
    page.get_by_role("button", name="Pulpit", exact=True).last.click()
    road = page.locator("table[aria-label='Trasy w drodze'] tbody tr")
    road.first.wait_for()
    assert road.count() == 1 and "→" in road.first.inner_text()
    road.first.click()                                                                 # klik = lista + szuflada tej trasy
    page.wait_for_selector(".drawer")
    page.keyboard.press("Escape")
    page.keyboard.press("0")                                                           # skrót do pulpitu
    page.wait_for_selector("[data-testid=dashboard]")
    page.get_by_label("Pokazuj pulpit po otwarciu Kalkulatora").uncheck()
    page.reload()
    page.wait_for_selector("tr.row-route")
    assert not errors
    ctx.close()


def test_dashboard_fits_narrow_screens(make_stack, browser):
    s = make_stack()
    for width in (1280, 800, 390):
        ctx = browser.new_context(viewport={"width": width, "height": 900})
        ctx.add_init_script(FIRST_VISIT)
        page = ctx.new_page()
        page.goto(s.api_url + "/")
        page.wait_for_selector("[data-testid=dashboard]")
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1, width
        ctx.close()


def test_route_list_is_shown_as_cards_on_a_phone(make_stack, browser):
    """Telefon: lista tras to karty z nazwami pól (nie tabela przewijana w bok); akcje trasy są pod ręką."""
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
    page = ctx.new_page()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    assert not page.locator("table.grid thead").is_visible()
    row = page.locator("tr.row-child").first
    row.scroll_into_view_if_needed()
    labels = row.locator("td[data-label]").evaluate_all("t => t.filter(x => x.offsetParent).map(x => x.dataset.label)")
    assert "Fracht (€)" in labels and "Terminy" in labels, labels
    box = row.bounding_box()
    assert box["width"] <= 390 and box["x"] >= 0                                                       # cała karta mieści się na ekranie
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1
    assert page.locator(".table-scroll:has(table.grid)").evaluate("e => e.scrollWidth - e.clientWidth") <= 1
    page.locator("tr.row-route").first.get_by_title("Szczegóły trasy").click()
    page.wait_for_selector(".drawer")
    ctx.close()


def test_map_panel_leg_table_is_not_clipped(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Mapa").click()
    page.wait_for_selector("table[aria-label='Odcinki trasy'] tbody tr")
    assert page.locator(".map-side").evaluate("e => e.scrollWidth - e.clientWidth") <= 1
