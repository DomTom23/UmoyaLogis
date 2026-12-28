"""Mapa Symulatora w React: numerowane pinezki na wierzchu (nic nie kryje punktów), dymek odcinka po najechaniu (skąd, dokąd, km, godziny), osobne warstwy pozostałych wariantów
oraz edycja zleceń w tabelach panelu wariantu (zleceniodawca, miejsca, daty, LDM, waga, cena)."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example

ROUTE_POINT_JS = """() => {
  const ps = [...document.querySelectorAll('.sim-map path')].filter(p => p.getAttribute('stroke-width') === '18');
  let best = null, bl = 0; ps.forEach(p => { const l = p.getTotalLength(); if (l > bl) { bl = l; best = p; } });
  const q = best.getPointAtLength(bl / 2), m = best.getScreenCTM();
  return { x: q.x * m.a + q.y * m.c + m.e, y: q.x * m.b + q.y * m.d + m.f };
}"""


def open_best_variant(page):
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    page.wait_for_selector(".pin", timeout=30000)


def test_map_pins_are_numbered_on_top_and_route_shows_info_on_hover(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_timeout(1000)                                                              # pinezki są przerysowywane, gdy dojdą szare trasy pozostałych wariantów
    pins = page.locator(".pin")
    assert pins.count() >= 2
    texts = [p.inner_text() for p in pins.all()]
    assert all(re.fullmatch(r"[SRW]\w*|\d+(,\d+)*", t) for t in texts), texts          # numery kroków jak w „Przebiegu krok po kroku”, w tym samym miejscu łączone („1,2”)
    # żaden punkt nie jest zakryty (ani przez podpis wariantu #, ani przez linię): w środku pinezki leży ona sama
    for i in range(pins.count()):
        pins.nth(i).evaluate("e => e.scrollIntoView({ block: 'center' })")                                            # elementFromPoint działa tylko w widocznej części strony
        box = pins.nth(i).bounding_box()
        top = page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e ? e.outerHTML.slice(0, 120) + ' | ' + (e.closest('.pin') ? 'PIN' : 'INNE') : 'BRAK'; }", [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
        assert top.endswith("PIN"), f"pinezka {texts[i]} jest zakryta: {top}"
    assert page.locator(".map-legend").count() == 1                                    # legenda jak w Streamlicie
    # najechanie na trasę: dymek z odcinkiem, km i godzinami
    pt = page.evaluate(ROUTE_POINT_JS)
    page.mouse.move(pt["x"], pt["y"])
    page.wait_for_selector(".leaflet-tooltip")
    tip = page.locator(".leaflet-tooltip").first.inner_text()
    assert re.search(r"Odcinek \d+", tip) and " km " in tip and " h" in tip, tip


def test_variant_panel_tables_allow_editing_orders(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    # moduł „Zlecenia w wariancie - edycja” (pod krokami trasy) ma tabelę „Zlecenia w wariancie - edycja” z edytowalnymi komórkami
    first = page.locator(".variant-editor tbody tr").first
    oid = first.locator("td.strong").inner_text().strip()
    client = page.get_by_label(f"Zleceniodawca {oid}")
    client.fill("Nowy z panelu")
    client.press("Enter")
    price = page.get_by_label(f"Cena (EUR) {oid}")
    price.fill("2222")
    price.press("Enter")
    page.get_by_label(f"Data załadunku {oid}").fill("2026-10-08")
    assert poll(lambda: (lambda r: r.get("client") == "Nowy z panelu" and r.get("price_eur") == 2222 and str(r.get("load_date"))[:10] == "2026-10-08")(
        next((r for r in s.api("/api/sim/workspace").get("base", []) if r["id"] == oid), {})), timeout=20)
    # miejsce załadunku: okienko z krajem, kodem i miejscowością
    page.get_by_role("button", name=re.compile(f"Zmień: Załadunek {oid}")).click()
    pop = page.get_by_role("menu", name=re.compile(f"Zmień Załadunek {oid}"))
    pop.wait_for()
    pop.get_by_label("Miejscowość").fill("Testowo")
    pop.get_by_role("button", name="Zapisz").click()
    assert poll(lambda: next((r for r in s.api("/api/sim/workspace").get("base", []) if r["id"] == oid), {}).get("start_city") == "Testowo", timeout=20)
    # druga zakładka („Zlecenia w wariancie”) też edytuje te same wartości
    page.locator("[data-mod=zlecenia] > summary").click()
    orders = page.locator("[data-mod=zlecenia]")                                            # te same pola są też w module edycji, więc zakres: moduł „Zlecenia w wariancie”
    assert orders.get_by_label(f"Zleceniodawca {oid}").input_value() == "Nowy z panelu"
    assert orders.get_by_role("button", name=re.compile(f"Zmień: Rozładunek {oid}")).count() == 1
