"""Układ ekranu wariantów (ustawiony przez użytkownika w atrapie): baner, ranking z 10 kolumnami, rząd Ponów / Zafixowane / Zapisane, szczegóły wariantu w modułach
(mapa 7/12 obok wskaźników, trasy i ostrzeżeń), krok po kroku, edycja zleceń, zlecenia (zwinięte) i na końcu start i punkty dodatkowe; poniżej 1280 px moduły idą jeden pod drugim."""
import re

from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_map import open_best_variant

BOX_JS = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height }; }"""


def box(page, sel):
    return page.evaluate(BOX_JS, sel)


def test_variant_modules_follow_the_chosen_layout(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1600, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_selector(".steps tbody tr")
    page.get_by_text("Start pojazdu i punkty dodatkowe").wait_for()
    b = {k: box(page, sel) for k, sel in {
        "banner": ".best-banner", "ranking": "table.ranking", "row": ".vs-row", "head": ".vd-head", "mapa": "[data-mod=mapa]", "kpi": "[data-mod=kpi]", "trasa": "[data-mod=trasa]",
        "alerty": "[data-mod=alerty]", "kroki": "[data-mod=kroki]", "edycja": "[data-mod=edycja]", "zlecenia": "[data-mod=zlecenia]", "start": "details.sim-fold:not(.saved-rankings)"}.items()}
    assert all(b.values()), [k for k, v in b.items() if not v]
    # kolejność od góry: baner, ranking, rząd, nagłówek wariantu, mapa, kroki, edycja, zlecenia, start
    order = ["banner", "ranking", "row", "head", "mapa", "kroki", "edycja", "zlecenia", "start"]
    ys = [b[k]["y"] for k in order]
    assert ys == sorted(ys), dict(zip(order, ys))
    # mapa po lewej (ok. 7/12), wskaźniki, trasa i ostrzeżenia w kolumnie obok (ok. 5/12), jedno pod drugim
    assert b["kpi"]["x"] > b["mapa"]["x"] + b["mapa"]["w"] - 2 and abs(b["kpi"]["y"] - b["mapa"]["y"]) < 2
    assert b["mapa"]["w"] > b["kpi"]["w"] and b["trasa"]["y"] > b["kpi"]["y"] + b["kpi"]["h"] - 2 and b["alerty"]["y"] > b["trasa"]["y"] + b["trasa"]["h"] - 2
    assert abs(b["trasa"]["x"] - b["kpi"]["x"]) < 2 and abs(b["kroki"]["x"] - b["mapa"]["x"]) < 2
    # rząd pod rankingiem: ponów obliczenia, zapisane rankingi (zafixowane tylko, gdy są) - obok siebie
    assert page.locator(".vs-row .recompute-row").count() == 1 and page.locator(".vs-row [data-mod=zapisane]").count() == 1
    assert abs(box(page, ".vs-row .recompute-row")["y"] - box(page, ".vs-row [data-mod=zapisane]")["y"]) < 2
    # ranking: domyślnie 10 kolumn (bez trasy i harmonogramu); „Zlecenia w wariancie” zwinięte, a stan zwinięcia pamiętany
    heads = [h.inner_text().strip().casefold() for h in page.locator(".ranking thead th").all()]
    assert heads[:2] == ["#", "zlecenia"] and "zysk/dzień" in heads and "dni" in heads and "trasa" not in heads and "harmonogram" not in heads
    assert page.locator("[data-mod=zlecenia]").get_attribute("open") is None
    page.locator("[data-mod=zlecenia] > summary").click()
    page.wait_for_selector("[data-mod=zlecenia] .orders-tab")
    page.reload()
    page.wait_for_selector(".sim-layout")
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector("[data-mod=zlecenia] .orders-tab", timeout=30000)                       # po odświeżeniu moduł zostaje otwarty


def test_variant_modules_stack_on_a_narrower_window(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1150, "height": 1000})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_best_variant(page)
    page.wait_for_selector("[data-mod=kpi]")
    m, k = box(page, "[data-mod=mapa]"), box(page, "[data-mod=kpi]")
    assert k["y"] > m["y"] + m["h"] - 2 and abs(k["x"] - m["x"]) < 2                          # poniżej 1280 px: mapa, potem wskaźniki
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
