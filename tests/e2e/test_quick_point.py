"""Szybkie dodanie punktu dodatkowego przy tabeli zleceń Symulatora (kraj + kod; opcjonalnie data, LDM, waga, kwota) i jego numer w „Przebiegu krok po kroku” = numer pinezki na mapie."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_map import open_best_variant
from tests.e2e.test_simulator_steps import steps, until


def points(s) -> list[dict]:
    return s.api("/api/sim/workspace").get("points", [])


def test_quick_point_next_to_the_orders_table_closes_with_esc_and_shows_up_in_steps(make_stack, page):
    s = make_stack()
    page.set_viewport_size({"width": 1500, "height": 1100})
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="2 · Zlecenia").click()
    page.get_by_role("button", name=re.compile("Dodaj punkt dodatkowy")).click()
    dlg = page.get_by_role("dialog", name="Dodaj punkt dodatkowy")
    dlg.wait_for()
    # Esc zamyka okno
    page.keyboard.press("Escape")
    dlg.wait_for(state="detached")
    page.get_by_role("button", name=re.compile("Dodaj punkt dodatkowy")).click()
    dlg.wait_for()

    add = dlg.get_by_role("button", name="Dodaj punkt", exact=True)
    assert add.is_disabled()                                                         # bez kodu pocztowego nie ma punktu
    dlg.get_by_label("Nowy punkt: kraj", exact=True).fill("DE")
    dlg.get_by_label("Nowy punkt: kod", exact=True).fill("20095")
    dlg.get_by_label("Nowy punkt: opis", exact=True).fill("Hamburg")
    assert add.is_enabled()
    add.click()                                                                      # sam kraj + kod = zwykły przystanek
    assert poll(lambda: [(p["country"], p["postal"], p["desc"], p["ldm"]) for p in points(s)] == [("DE", "20095", "Hamburg", None)], timeout=20)
    dlg.get_by_role("region", name="Dodane punkty").wait_for()

    # ładunek (LDM) wymaga miejsca zrzutu: do czasu jego podania przycisk jest wyłączony
    dlg.get_by_label("Nowy punkt: kraj", exact=True).fill("DE")
    dlg.get_by_label("Nowy punkt: kod", exact=True).fill("10115")
    dlg.get_by_label("Nowy punkt: LDM", exact=True).fill("2")
    dlg.get_by_label("Nowy punkt: kwota", exact=True).fill("600")
    dlg.get_by_label("Nowy punkt: data odbioru", exact=True).fill("2026-10-09")
    assert add.is_disabled() and "zrzut" in dlg.locator(".alert.warn").inner_text()
    dlg.get_by_label("Nowy punkt: zrzut kod", exact=True).fill("75001")
    dlg.get_by_label("Nowy punkt: zrzut kraj", exact=True).fill("FR")
    add.click()
    assert poll(lambda: len(points(s)) == 2 and (points(s)[1]["ldm"], points(s)[1]["price"], points(s)[1]["drop_postal"], points(s)[1]["date"]) == (2, 600, "75001", "2026-10-09"), timeout=20)
    # punkt można usunąć z listy w oknie; zostaje zwykły przystanek
    dlg.get_by_role("button", name="Usuń punkt dodatkowy 2").click()
    assert poll(lambda: len(points(s)) == 1, timeout=20)
    page.keyboard.press("Escape")
    dlg.wait_for(state="detached")

    # ranking liczy się z punktem; w „krok po kroku” punkt ma swój numer, a numery tabeli = numery pinezek na mapie
    open_best_variant(page)
    page.wait_for_selector(".steps tbody tr")
    assert until(page, lambda: any("Punkt dodatkowy" in r["Operacja"] for r in steps(page)), 30)
    rows = steps(page)
    nums = [r["Krok"] for r in rows]
    digits = [n for n in nums if n.isdigit()]
    assert digits == [str(i) for i in range(1, len(digits) + 1)]                    # punkt dodatkowy nie psuje numeracji
    wrow = next(r for r in rows if "Punkt dodatkowy" in r["Operacja"])
    pins = {n for t in [p.inner_text() for p in page.locator(".pin").all()] for n in t.split(",")}
    assert pins == set(nums) and wrow["Krok"] in pins, (pins, nums)
    page.get_by_role("button", name=re.compile("Dodaj punkt dodatkowy")).click()    # to samo okno jest też w rankingu wariantów
    dlg.wait_for()
    page.keyboard.press("Escape")
    dlg.wait_for(state="detached")
