"""„Przebieg krok po kroku” w Symulatorze (React): numeracja zgodna z pinezkami mapy, ręczna kolejność punktów (strzałki i przeciąganie), edycja zleceń w komórkach tabeli
oraz przybliżanie mapy kółkiem tylko z Ctrl."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_map import open_best_variant

STEPS_JS = """() => {
  const head = [...document.querySelectorAll('.steps thead th')].map(th => th.textContent.trim());
  const rows = [...document.querySelectorAll('.steps tbody tr')].map(tr => [...tr.querySelectorAll('td')].map(td => td.textContent.trim()));
  return { head, rows };
}"""


def steps(page) -> list[dict]:
    d = page.evaluate(STEPS_JS)
    return [dict(zip(d["head"], r)) for r in d["rows"]]


def until(page, fn, timeout=20.0):
    """Czeka na warunek bez blokowania zdarzeń przeglądarki (``time.sleep`` je wstrzymuje)."""
    waited = 0
    while waited < timeout * 1000:
        v = fn()
        if v:
            return v
        page.wait_for_timeout(200)
        waited += 200
    return fn()


def sequence(page) -> list[tuple[str, str]]:
    return [(r["Operacja"], r["Zlecenie"]) for r in steps(page)]


def test_step_numbers_match_map_pins_and_order_can_be_changed(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_selector(".steps tbody tr")

    # numery kroków w tabeli = numery na pinezkach (pinezki w tym samym miejscu łączą się w „1,2”)
    rows = steps(page)
    nums = [r["Krok"] for r in rows]
    assert nums[0] in ("S", "1") and [n for n in nums if n.isdigit()] == [str(i) for i in range(1, len([n for n in nums if n.isdigit()]) + 1)]
    pins = {n for t in [p.inner_text() for p in page.locator(".pin").all()] for n in t.split(",")}
    assert pins == set(nums), (pins, nums)

    # strzałką w górę przesuwamy pierwszy krok, który się da (nie każdy ruch jest dozwolony: rozładunek nie może wyprzedzić załadunku, naczepa ma limit)
    before = sequence(page)
    ups = page.locator(".steps button.mv[aria-label$='wyżej']")
    moved = None
    for i in range(ups.count()):
        btn = ups.nth(i)
        if not btn.is_enabled():
            continue
        btn.click()
        if until(page, lambda: sequence(page) != before or page.locator(".steps ~ .alert, .detail-scroll .alert[role=alert]").count() > 0, 15) and sequence(page) != before:
            moved = sequence(page)
            break
        page.wait_for_selector(".steps tbody tr")
    assert moved is not None and sorted(moved) == sorted(before) and moved != before         # ten sam zestaw przystanków, inna kolejność
    assert [r["Krok"] for r in steps(page)] == nums                                          # numeracja nadal 1, 2, 3... po kolei
    assert until(page, lambda: "✏" in page.locator(".ranking tbody tr").first.inner_text() or "✏" in page.locator(".ranking").inner_text(), 15)
    pins_after = {n for t in [p.inner_text() for p in page.locator(".pin").all()] for n in t.split(",")}
    assert pins_after == set(nums)

    # przeciągnięcie wraca do poprzedniej kolejności: znajdujemy przesunięty wiersz (różnica między kolejnościami) i upuszczamy go z powrotem
    diff = [i for i in range(len(before)) if before[i] != moved[i]]
    assert len(diff) == 2
    lo = diff[0]
    grips = page.locator(".steps .grip")
    rows_loc = page.locator(".steps tbody tr")
    # po przesunięciu „w górę” wiersz z pierwotnego miejsca ``lo + 1`` stoi na ``lo``: oddajemy go za wiersz ``lo + 1``
    grip = rows_loc.nth(lo).locator(".grip")
    target = rows_loc.nth(lo + 1)
    box = target.bounding_box()
    grip.drag_to(target, target_position={"x": box["width"] / 2, "y": box["height"] - 3})
    assert until(page, lambda: sequence(page) == before, 15), (sequence(page), before)
    assert grips.count() >= 2


def test_step_table_edits_orders_and_is_shared_with_the_other_tables(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_selector(".steps tbody tr")
    first = next(r for r in steps(page) if "Załadunek" in r["Operacja"])
    oid, n = first["Zlecenie"], first["Krok"]
    client = page.get_by_label(f"Krok {n} {oid}: zleceniodawca")
    client.fill("Z kroku")
    client.press("Enter")
    ldm = page.get_by_label(f"Krok {n} {oid}: LDM", exact=True)
    ldm.fill("1,5")
    ldm.press("Enter")
    assert poll(lambda: (lambda r: r.get("client") == "Z kroku" and r.get("ldm") == 1.5)(
        next((r for r in s.api("/api/sim/workspace").get("base", []) if r["id"] == oid), {})), timeout=20)
    # ta sama zmiana jest w tabeli zleceń wariantu (jedna baza zleceń)
    page.locator("[data-mod=zlecenia] > summary").click()
    assert page.locator("[data-mod=zlecenia]").get_by_label(f"Zleceniodawca {oid}").input_value() == "Z kroku"


def test_map_zooms_only_with_ctrl_and_wheel_otherwise_scrolls_the_page(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    mapbox = page.locator(".sim-detail .leaflet-container")
    mapbox.scroll_into_view_if_needed()

    def over_map():
        """Kursor w środku mapy (po przewinięciu strony mapa jest gdzie indziej, więc położenie liczymy za każdym razem)."""
        mapbox.scroll_into_view_if_needed()
        b = mapbox.bounding_box()
        page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)

    def span() -> float:
        """Odległość między skrajnymi pinezkami na mapie: zmienia się tylko przy zmianie przybliżenia (przewinięcie strony przesuwa obie tak samo)."""
        return page.evaluate("""() => {
          const ps = [...document.querySelectorAll('.sim-detail .leaflet-container .pin')].map(p => p.getBoundingClientRect()).filter(r => r.width > 0);
          if (ps.length < 2) return 0;
          const a = ps[0], b = ps[ps.length - 1];
          return Math.hypot(a.x - b.x, a.y - b.y);
        }""")

    assert until(page, lambda: span() > 5, 20)
    base = span()
    over_map()
    page.mouse.wheel(0, 300)                                                               # bez Ctrl: strona się przewija, mapa nie przybliża
    page.wait_for_timeout(900)
    assert abs(span() - base) < 1.0
    assert page.locator(".map-hint").count() >= 1 and "Ctrl" in page.locator(".map-hint").first.text_content()
    over_map()
    page.keyboard.down("Control")
    page.mouse.wheel(0, -500)                                                              # z Ctrl: przybliżenie
    page.keyboard.up("Control")
    assert until(page, lambda: abs(span() - base) > 5, 10), (span(), base)
