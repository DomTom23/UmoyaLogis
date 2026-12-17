"""Kalkulator -> Symulator: mapa tylko z wybraną trasą, zafixowane zlecenia (status w pamięci, lista „Dodaj”), przekazanie wariantu do Symulatora
(dalej na jego podstawie i trasa powrotna)."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_parity import open_variants, until


def test_calculator_map_shows_only_the_selected_route(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    routes = s.fleet()
    assert len(routes) == 2
    legs = lambda r: sum(1 for leg in s.api(f"/api/variants/{r['variant_id']}/map")["legs"] if len(leg) > 1)
    n0, n1 = legs(routes[0]), legs(routes[1])
    assert n0 != n1                                                        # trasy mają różną liczbę odcinków: widać, czy rysowana jest jedna, czy obie naraz
    blue = lambda: page.locator(".leaflet-overlay-pane path[stroke='#2563eb']").count()
    page.get_by_role("button", name="Mapa").click()
    page.wait_for_selector(".leaflet-container")
    sel = page.get_by_label("Trasa na mapie")
    assert sel.locator("option").count() == 2 and sel.input_value() == str(routes[0]["route_id"])
    assert until(page, lambda: blue() == n0, 20), (blue(), n0)             # tylko pierwsza trasa
    sel.select_option(str(routes[1]["route_id"]))
    assert until(page, lambda: blue() == n1, 20), (blue(), n1)             # po zmianie tylko druga, a nie obie razem
    # trasa otwarta w tabeli (kliknięcie wiersza) jest tą, którą pokazuje mapa
    page.get_by_role("button", name="Lista").click()
    page.locator("tr.row-route").first.get_by_title("Szczegóły trasy").click()
    page.wait_for_selector(".drawer")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Mapa").click()
    assert page.get_by_label("Trasa na mapie").input_value() == str(routes[0]["route_id"])
    assert until(page, lambda: blue() == n0, 20)


def test_fixed_orders_panel_status_and_deploy_list(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_variants(page)
    rows = page.locator(".ranking tbody tr")
    assert "T3" in rows.nth(2).inner_text()
    rows.nth(2).click()                                                    # wariant T3 + T7
    page.wait_for_selector(".variant-editor tbody tr")
    page.get_by_label("Zafixuj T3").check()
    panel = page.get_by_label("Zafixowane zlecenia", exact=True).first
    panel.wait_for()
    assert "T3" in panel.inner_text() and "czeka na „Ponów obliczenia”" in panel.inner_text()      # status zafixowanego zlecenia
    assert page.locator(".variant-editor .badge.fixed").first.inner_text() == "zafixowane"
    # lista „Dodaj” w innym wariancie zaczyna się od zafixowanych (do wdrożenia)
    rows.nth(0).click()
    page.wait_for_selector(".variant-editor tbody tr")
    select = page.get_by_label("Dodaj zlecenie do wariantu")
    group = select.locator("optgroup").first
    assert group.get_attribute("label").startswith("📌 Zafixowane") and group.locator("option").count() == 1 and "T3" in group.locator("option").first.inner_text()
    page.get_by_role("button", name="Wdróż zafixowane").click()
    assert page.locator(".editor-add .chip-add.fixed").inner_text().startswith("📌 T3")
    page.get_by_role("button", name="Zapisz zmiany w wariancie").click()
    page.wait_for_selector(".ranking tbody tr:has-text('✏️')")
    assert "T3" in page.locator(".sim-detail h3").inner_text()
    # zafixowane zostaje w pamięci (stan roboczy na serwerze) razem ze statusem - także po odświeżeniu strony
    assert poll(lambda: s.api("/api/sim/workspace").get("fixed") == ["T3"], timeout=20)
    page.reload()
    page.wait_for_selector(".sim-layout")
    open_variants(page)
    panel = page.get_by_label("Zafixowane zlecenia", exact=True).first
    panel.wait_for()
    assert "T3" in panel.inner_text()
    page.get_by_label("Odfixuj T3").click()
    assert until(page, lambda: page.get_by_label("Zafixowane zlecenia", exact=True).count() == 0, 20)          # nic nie czeka i nic nie jest zafixowane: panel znika
    assert poll(lambda: s.api("/api/sim/workspace").get("fixed") == [], timeout=20)


def test_variant_goes_from_calculator_to_simulator_and_return_trip(make_stack, page):
    s = make_stack()
    page.request.put(s.api_url + "/api/sim/settings", data={"values": {"s_gap": 0, "s_win": False}})        # daty tras z Kalkulatora (listopad) i przykładowych ofert (październik) nie są tu tematem
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    route = s.fleet()[0]
    # 1) dalej na podstawie wariantu: zlecenia trasy jako obowiązkowe, start z bazy auta
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name=re.compile("Pracuj dalej w Symulatorze")).click()
    dialog = page.get_by_role("dialog", name="Pracuj dalej w Symulatorze")
    dialog.wait_for()
    page.keyboard.press("Escape")                                                  # Esc zamyka okno
    dialog.wait_for(state="detached")
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name=re.compile("Pracuj dalej w Symulatorze")).click()
    page.get_by_label("Kod pocztowy powrotu").fill("62-800")                       # z powrotem do bazy po ostatnim rozładunku
    page.get_by_role("button", name="Otwórz w Symulatorze").click()
    page.wait_for_selector(".sim-layout")
    assert page.url.rstrip("/").endswith("/symulator")
    banner = page.get_by_label("Praca na podstawie trasy z Kalkulatora")
    banner.wait_for()
    assert route["code"] in banner.inner_text() and "obowiązkowe w każdym wariancie" in banner.inner_text() and "T1" in banner.inner_text()
    ws = s.api("/api/sim/workspace")
    assert [o["postal"] for o in ws["owned"]] == ["22113", "38304"] and ws["returnTo"] == {"country": "PL", "postal": "62-800"}
    set_ = s.api("/api/sim/settings")["import"]
    assert (set_["origin_country"], set_["origin_postal"]) == ("PL", "62-800")
    # panel startu pokazuje zlecenia posiadane z trasy i miejsce powrotu; wczytanie ofert i ranking liczą się razem z nimi
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()
    page.get_by_role("button", name="Wczytaj przykład").click()
    page.get_by_role("button", name="Szukaj doładunków").click()
    page.wait_for_selector(".sim-grid tbody tr")
    log: list = []
    page.on("response", lambda r: log.append(r) if r.url.endswith("/api/sim/search") and r.request.method == "POST" else None)
    page.get_by_role("tab", name="3 · Warianty").click()
    assert until(page, lambda: bool(log) and log[-1].json().get("forced") == ["O1", "O2"], 90)
    assert log[-1].json()["returns"] is True
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert all("O1" in r.locator("td").nth(1).inner_text() and "O2" in r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all())
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .chain .stop.k-R")                         # powrót jest w przebiegu wariantu
    assert "Powrót" in page.locator(".sim-detail .chain").inner_text()
    # 2) wracamy do Kalkulatora i szukamy trasy powrotnej od końca tej samej trasy
    page.get_by_role("button", name=re.compile("Wróć do Kalkulatora")).click()
    page.wait_for_selector("tr.row-route")
    page.locator("tr.row-route").first.get_by_title("Więcej").click()
    page.get_by_role("button", name=re.compile("Pracuj dalej w Symulatorze")).click()
    page.get_by_text("Znajdź trasę powrotną").click()
    page.get_by_role("button", name="Otwórz w Symulatorze").click()
    banner = page.get_by_label("Praca na podstawie trasy z Kalkulatora")
    banner.wait_for()
    page.wait_for_function("[...document.querySelectorAll('[aria-label=\"Praca na podstawie trasy z Kalkulatora\"]')].some(e => e.innerText.includes('Trasa powrotna'))", timeout=20000)    # poprzedni baner (tryb „dołóż”) znika dopiero po zapisie nowego
    assert "Trasa powrotna" in banner.inner_text()
    ws2 = s.api("/api/sim/workspace")
    assert ws2["owned"] == [] and ws2["returnTo"] == {"country": "PL", "postal": "62-800"} and ws2["fromCalculator"]["mode"] == "return"
    set2 = s.api("/api/sim/settings")["import"]
    assert (set2["origin_country"], set2["origin_postal"]) == ("GB", "WR14 1JJ")                  # start tam, gdzie kończy się trasa (ostatni rozładunek)
    assert ws2["startManual"] is True and ws2["startAt"].startswith("2026-12")
