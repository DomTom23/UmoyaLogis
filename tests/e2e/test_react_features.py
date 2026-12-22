"""Kalkulator w React: kolejność punktów, punkty dodatkowe, dane zlecenia, punkty pośrednie na mapie, konflikt dwóch osób."""
from tests.e2e.conftest import poll


def stops(s):
    return s.api("/api/variants/%d/stops" % s.fleet()[0]["variant_id"])["stops"]


def test_stops_waypoints_order_data_in_drawer(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_title("Szczegóły trasy").first.click()
    page.get_by_role("button", name="Przebieg trasy").click()
    page.wait_for_selector(".drawer table.stops tbody tr")
    rows = page.locator(".drawer table.stops tbody tr")
    assert rows.count() == 4
    before = [x["order_id"] for x in stops(s)]
    rows.nth(1).get_by_title("Później").click()
    assert poll(lambda: [x["order_id"] for x in stops(s)] != before)
    page.locator(".drawer .wp-box label.field:has-text('Kod pocztowy') input").fill("00-001")
    page.locator(".drawer .wp-box label.field:has-text('Miejscowość') input").fill("Warszawa")
    page.get_by_role("button", name="Dodaj punkt dodatkowy").click()
    assert poll(lambda: stops(s)[-1]["kind"] == "W" and stops(s)[-1]["place"].endswith("Warszawa"))
    page.once("dialog", lambda d: d.accept())
    page.locator(".drawer table.stops tbody tr").last.get_by_title("Usuń").click()
    assert poll(lambda: all(x["kind"] != "W" for x in stops(s)))
    page.get_by_role("button", name="Dane zleceń").click()
    page.get_by_role("button", name="Edytuj").first.click()
    page.get_by_label("LDM").fill("7")
    page.get_by_label("Data rozładunku").fill("2026-12-10")
    page.get_by_role("button", name="Zapisz zmiany").click()
    kid = poll(lambda: (k := s.fleet()[0]["children"][0])["LDM"] == 7 and k)
    assert kid and kid["Koniec/Rozładunek"] == "10.12.2026"


def test_map_vias_add_drag_remove(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    var = s.fleet()[0]["variant_id"]
    vias = lambda: s.api(f"/api/variants/{var}/map")["vias"]
    page.get_by_role("button", name="Mapa").click()
    page.wait_for_selector(".leaflet-container")
    assert page.locator(".map-bar select option").count() >= 1
    page.wait_for_selector(".leaflet-overlay-pane path", state="attached")                  # mapa pokazuje jedną (wybraną) trasę - edycję dróg zaczynamy od niej
    page.get_by_role("button", name="Edytuj drogi na mapie").click()      # edytor przebiegu trasy (okno z mapą)
    page.wait_for_selector(".route-editor path.leaflet-interactive")
    pt = None
    for _ in range(20):                                       # czekamy, aż dojdzie warstwa klikalna (pogrubiona linia trasy)
        pt = page.evaluate("""() => {
          const paths=[...document.querySelectorAll('path.leaflet-interactive')].filter(p=>p.getAttribute('stroke-width')==='18');
          if(!paths.length) return null; const p=paths[0]; const q=p.getPointAtLength(p.getTotalLength()/2); const m=p.getScreenCTM();
          return {x: m.a*q.x+m.c*q.y+m.e, y: m.b*q.x+m.d*q.y+m.f}; }""")
        if pt:
            break
        page.wait_for_timeout(300)
    assert pt
    page.mouse.move(pt["x"], pt["y"])                           # przeciągnięcie fragmentu linii = nowy punkt pośredni
    page.mouse.down()
    page.mouse.move(pt["x"] + 15, pt["y"] + 15, steps=3)
    page.mouse.move(pt["x"] + 40, pt["y"] - 30, steps=6)
    page.mouse.up()
    assert poll(lambda: len(vias()) == 1)
    page.wait_for_selector(".via-list li")                      # punkt widać też na liście z boku
    first = vias()[0]
    dot = page.locator(".via-dot").first
    dot.wait_for()
    bb = dot.bounding_box()
    cx, cy = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 10, cy + 10, steps=3)
    page.mouse.move(cx + 70, cy - 50, steps=8)
    page.mouse.up()
    assert poll(lambda: vias() and (vias()[0]["lat"], vias()[0]["lon"]) != (first["lat"], first["lon"]))   # przeciągnięcie zmienia przebieg
    km_before = s.fleet()[0]["route_info"]["km"]
    page.locator(".via-dot").first.click(button="right")                                                  # prawy przycisk usuwa punkt
    assert poll(lambda: vias() == [])
    assert s.fleet()[0]["route_info"]["km"] != km_before                                                  # trasa przeliczona na nowo
    page.get_by_role("button", name="Przelicz trasę ponownie").click()
    page.wait_for_selector(".toast.ok:has-text('przeliczona')")


def test_concurrent_edit_conflict_warns_and_does_not_overwrite(make_stack, browser):
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 1650, "height": 1000})
    ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
    a, b = ctx.new_page(), ctx.new_page()
    a.goto(s.api_url + "/")
    b.goto(s.api_url + "/")
    a.wait_for_selector("tr.row-child")
    b.wait_for_selector("tr.row-child")
    b.route("**/api/vehicles/*/fleet*", lambda r: r.abort())                # karta B zostaje ze starymi danymi
    a.locator("tr.row-child").nth(0).locator("td").nth(3).locator(".editable").click()
    a.locator(".cell-input").fill("Klient A")
    a.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["Zleceniodawca"] == "Klient A")
    b.locator("tr.row-child").nth(0).locator("td").nth(3).locator(".editable").click()
    b.locator(".cell-input").fill("Klient B")
    b.keyboard.press("Enter")
    b.wait_for_selector(".toast.warn")
    assert "Wczytano najnowszą" in b.locator(".toast.warn").inner_text()
    assert s.fleet()[0]["children"][0]["Zleceniodawca"] == "Klient A"      # dane z karty A nie zostały nadpisane
    ctx.close()
