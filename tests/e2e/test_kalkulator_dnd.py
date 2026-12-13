"""Kalkulator: przeciąganie (zlecenia między trasami, kolejność tras, zlecenia z puli na trasę, kolejność punktów), „Cofnij” i skróty klawiszowe."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_offers_compare import seed_pool


def ids(s, vid=1):
    return [[c["order_id"] for c in r["children"]] for r in s.fleet(vid)]


def open_list(page, s):
    page.set_viewport_size({"width": 1650, "height": 1500})                 # lista ma wiersze wariantów - wyższy ekran, żeby cele upuszczania nie leżały na brzegu okna
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")


def test_drag_order_between_routes_new_route_and_undo(make_stack, page):
    s = make_stack()
    open_list(page, s)
    assert ids(s) == [["T1", "T2"], ["T3"]]
    page.get_by_label("Przeciągnij zlecenie T2").drag_to(page.locator("tr.row-route").nth(1))        # przeniesienie na inną trasę
    assert poll(lambda: ids(s) == [["T1"], ["T3", "T2"]])
    page.wait_for_selector("text=Przeniesiono T2")
    page.get_by_role("button", name="Cofnij").last.click()                                                # przycisk w komunikacie
    assert poll(lambda: ids(s) == [["T1", "T2"], ["T3"]])
    # Ctrl+Z: ostatnia zmiana też da się cofnąć z klawiatury
    page.get_by_label("Przeciągnij zlecenie T1").drag_to(page.locator("tr.row-child").filter(has=page.get_by_label("Przeciągnij zlecenie T3")))   # upuszczenie na zlecenie innej trasy = ta trasa
    assert poll(lambda: ids(s) == [["T2"], ["T3", "T1"]])
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("Control+z")
    assert poll(lambda: ids(s) == [["T1", "T2"], ["T3"]])
    # pasek „Nowa trasa” pojawia się podczas przeciągania zlecenia i tworzy trasę z tym zleceniem
    src = page.get_by_label("Przeciągnij zlecenie T2")
    src.hover()
    page.mouse.down()
    page.mouse.move(400, 300)
    page.mouse.move(420, 320)
    zone = page.get_by_role("region", name="Utwórz nową trasę")
    zone.wait_for()
    zone.hover()
    page.mouse.up()
    assert poll(lambda: ids(s) == [["T1"], ["T3"], ["T2"]])
    page.wait_for_selector("text=przeniesiono do nowej trasy")
    page.get_by_role("button", name="Cofnij").last.click()                                                # wraca zlecenie i znika nowa trasa
    assert poll(lambda: ids(s) == [["T1", "T2"], ["T3"]])


def test_drag_route_reorder_remove_with_undo_and_shortcuts(make_stack, page):
    s = make_stack()
    open_list(page, s)
    first_codes = [r["code"] for r in s.fleet()]
    page.get_by_label(f"Przeciągnij trasę {first_codes[1]}").drag_to(page.locator("tr.row-route").nth(0))
    assert poll(lambda: [r["code"] for r in s.fleet()] == first_codes[::-1])
    page.get_by_role("button", name="Cofnij").last.click()
    assert poll(lambda: [r["code"] for r in s.fleet()] == first_codes)
    # usunięcie zlecenia z menu bez pytania, z „Cofnij” (zlecenie wraca z ceną i resztą danych)
    price = [c for c in s.fleet()[0]["children"] if c["order_id"] == "T2"][0]["Frachty (€)"]
    page.locator("tr.row-child").filter(has=page.get_by_label("Przeciągnij zlecenie T2")).get_by_title("Więcej").click()
    page.get_by_role("button", name="Usuń zlecenie z trasy").click()
    assert poll(lambda: ids(s) == [["T1"], ["T3"]])
    page.get_by_role("button", name="Cofnij").last.click()
    assert poll(lambda: ids(s) == [["T1", "T2"], ["T3"]])
    assert [c for c in s.fleet()[0]["children"] if c["order_id"] == "T2"][0]["Frachty (€)"] == price
    # skróty: ? = pomoc (Esc zamyka), / = szukajka (filtruje wiersze), N = nowa trasa
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("?")
    page.get_by_role("dialog", name="Skróty i wskazówki").wait_for()
    page.keyboard.press("Escape")
    page.wait_for_selector("[role=dialog]", state="detached")
    page.keyboard.press("/")
    page.wait_for_function("document.activeElement && document.activeElement.id === 'global-search'")          # fokus ustawia się po przerysowaniu (setTimeout 0)
    page.keyboard.type("GOODFERRY")
    page.wait_for_function("document.querySelectorAll('tr.row-route').length === 1")
    page.get_by_label("Szukaj w trasach i zleceniach").fill("")
    page.locator("body").click(position={"x": 5, "y": 5})
    n = len(s.fleet())
    page.keyboard.press("n")
    assert poll(lambda: len(s.fleet()) == n + 1)


def test_drag_from_pool_to_route_card_and_stops_reorder(make_stack, page):
    s = make_stack()
    seed_pool(s)
    open_list(page, s)
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    second = s.fleet()[1]["code"]
    card = page.locator(".route-card", has_text=second)
    page.get_by_label("Przeciągnij zlecenie P1").drag_to(card)                                          # dodanie jednym przeciągnięciem
    assert poll(lambda: "P1" in ids(s)[1])
    page.wait_for_selector(".offers-grid tr.used:has-text('P1')")
    page.get_by_role("button", name="Cofnij").last.click()
    assert poll(lambda: "P1" not in ids(s)[1])
    # zaznaczone zlecenia jadą razem
    page.locator(".offers-grid tbody tr", has_text="P2").locator("input.check").check()
    page.locator(".offers-grid tbody tr", has_text="P3").locator("input.check").check()
    page.get_by_label("Przeciągnij zlecenie P2").drag_to(card)
    assert poll(lambda: {"P2", "P3"} <= set(ids(s)[1]))
    # kolejność punktów w szufladzie: przeciągnięcie wiersza
    page.get_by_role("button", name="Lista", exact=True).click()
    page.wait_for_selector("tr.row-route")
    page.get_by_title("Szczegóły trasy").first.click()
    page.locator(".drawer-tabs").get_by_role("button", name="Przebieg trasy").click()
    page.wait_for_selector("table.stops tbody tr")
    before = page.locator("table.stops tbody tr").nth(0).locator("td").nth(2).inner_text()
    page.get_by_label("Przeciągnij punkt 3").drag_to(page.locator("table.stops tbody tr").nth(0))
    first_cell = "(b) => { const r = document.querySelectorAll('table.stops tbody tr')[0]; return !!r && r.querySelectorAll('td')[2].innerText %s b; }"
    page.wait_for_function(first_cell % "!==", arg=before)
    page.get_by_role("button", name="Cofnij").last.click()
    page.wait_for_function(first_cell % "===", arg=before)


def test_map_tile_requests_carry_a_referer(make_stack, browser):
    """Kafelki OpenStreetMap odpowiadają „403 Access blocked”, gdy przeglądarka nie wyśle Referera (np. przez zbyt ostry Referrer-Policy)."""
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
    seen = []
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
    ctx.route("https://*.tile.openstreetmap.org/**", lambda route: (seen.append(route.request.headers.get("referer", "")), route.fulfill(status=200, body=png, content_type="image/png")))
    p = ctx.new_page()
    p.goto(s.api_url + "/")
    p.wait_for_selector("tr.row-route")
    p.get_by_role("button", name="Mapa").click()
    p.wait_for_selector(".leaflet-container")
    assert poll(lambda: len(seen) > 0)
    assert all(r.startswith(s.api_url) for r in seen), seen                     # adres strony (origin) idzie do serwera kafelków
    ctx.close()
