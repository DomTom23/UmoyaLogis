"""Symulator w React (/symulator): ustawienia, wczytanie ofert, kwalifikacja zleceń, ranking wariantów i wysyłka do Kalkulatora."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_layout import OVERFLOW_JS


def load_example(p):
    p.goto(p.url.split("/symulator")[0] + "/symulator")
    p.wait_for_selector(".sim-layout")
    p.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()      # bez internetu w testach
    p.get_by_role("button", name="Wczytaj przykład").click()
    p.get_by_role("button", name="Szukaj doładunków").click()
    p.wait_for_selector(".sim-grid tbody tr")


def test_simulator_flow_settings_orders_variants_and_send(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-settings")
    assert page.title().startswith("Symulator")
    # ustawienia wspólne (koszty) zapisują się same i są widoczne dla każdego formatu
    page.get_by_role("button", name="Koszty i ceny").click()                           # grupa jest domyślnie zwinięta
    page.get_by_label("Cena paliwa").fill("2.35")
    assert poll(lambda: s.api("/api/sim/settings")["values"]["s_fuel"] == 2.35)
    page.get_by_role("button", name="Szukanie doładunków").click()                    # zwinięcie / rozwinięcie grupy
    page.get_by_role("button", name="Szukanie doładunków").click()
    page.get_by_role("button", name="Duplikaty ofert").click()
    page.get_by_role("radio", name="Mocny").click()
    assert poll(lambda: s.api("/api/sim/settings")["values"]["s_dvar"] == 70.0)
    page.locator(".sim-group", has_text="Duplikaty ofert").get_by_role("radio", name="Standard").click()
    assert poll(lambda: s.api("/api/sim/settings")["values"]["s_dvar"] == 50.0)

    load_example(page)
    page.get_by_role("tab", name="2 · Zlecenia").wait_for()
    assert page.get_by_role("tab", name="2 · Zlecenia", selected=True).count() == 1       # po wczytaniu przeskakuje do zleceń
    n_orders = page.locator(".sim-grid tbody tr").count()
    assert n_orders >= 2 and page.locator(".kpi.accent b").inner_text().isdigit() and int(page.locator(".kpi.accent b").inner_text()) >= 2
    # filtr i usunięcie z wyszukiwania
    page.get_by_label("Szukaj zleceń").fill("zzzz-nie-ma")
    page.wait_for_selector("text=Brak zleceń spełniających filtr")
    page.get_by_label("Szukaj zleceń").fill("")
    first_id = re.match(r"[A-Za-z]+\d+", page.locator(".sim-grid tbody tr").first.locator("td").first.inner_text()).group(0)
    page.get_by_label(f"Usuń {first_id} z wyszukiwania").click()
    page.wait_for_selector("text=Usunięte z wyszukiwania")
    page.get_by_role("button", name="Przywróć wszystkie").click()
    page.wait_for_selector("text=Usunięte z wyszukiwania", state="detached")

    # ranking wariantów po drogach (atrapa Valhalli), mapa i wysyłka do Kalkulatora
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    assert page.locator(".sim-detail .chain .stop").count() >= 2
    n_routes = len(s.fleet())
    page.get_by_role("button", name="Wyślij do Kalkulatora").click()
    page.get_by_role("dialog").get_by_role("button", name="Wyślij").click()
    assert poll(lambda: len(s.fleet()) == n_routes + 1, timeout=30)
    page.get_by_role("button", name="Kalkulator", exact=True).click()                                # przełączenie modułu bez przeładowania
    page.wait_for_selector("tr.row-route")
    assert page.url.rstrip("/") == s.api_url


def test_simulator_esc_closes_send_dialog_and_layout(make_stack, browser):
    s = make_stack()
    problems = []
    for w, h in ((1280, 800), (390, 800)):
        ctx = browser.new_context(viewport={"width": w, "height": h})
        p = ctx.new_page()
        p.goto(s.api_url + "/symulator")
        p.wait_for_selector(".sim-layout")
        if w < 1100:
            p.get_by_role("button", name="Ustawienia").click()
            p.wait_for_selector(".sim-settings")
            p.keyboard.press("Escape")                                                      # Esc zamyka panel ustawień
            p.wait_for_selector(".sim-settings", state="hidden")
        load_example(p)
        p.wait_for_timeout(400)
        problems.extend(f"{w}px zlecenia: {x}" for x in p.evaluate(OVERFLOW_JS))
        p.get_by_role("tab", name="3 · Warianty").click()
        p.wait_for_selector(".ranking tbody tr", timeout=60000)
        p.locator(".ranking tbody tr").first.click()
        p.wait_for_selector(".sim-detail .leaflet-container")
        p.wait_for_timeout(400)
        problems.extend(f"{w}px warianty: {x}" for x in p.evaluate(OVERFLOW_JS))
        p.get_by_role("button", name="Wyślij do Kalkulatora").click()
        p.wait_for_selector("[role=dialog]")
        p.keyboard.press("Escape")                                                          # Esc zamyka okno wysyłki
        p.wait_for_selector("[role=dialog]", state="detached")
        ctx.close()
    assert not problems, "\n".join(problems)
