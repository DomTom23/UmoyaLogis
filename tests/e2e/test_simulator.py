"""Symulator w React (/symulator): ustawienia, wczytanie ofert, kwalifikacja zleceń, ranking wariantów i wysyłka do Kalkulatora."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_layout import OVERFLOW_JS


def load_example(p):
    p.goto(p.url.split("/symulator")[0] + "/symulator")
    p.wait_for_selector(".sim-layout")
    p.get_by_role("tab", name="1 · Dane").click()                                        # w karcie z wczytanymi ofertami start jest na „Zlecenia”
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


def test_simulator_workspace_survives_new_tab_and_other_device(make_stack, browser):
    """Wczytane oferty i poprawki są na serwerze: widać je po odświeżeniu, w nowej karcie i w innej przeglądarce."""
    s = make_stack()
    ctx1 = browser.new_context(viewport={"width": 1280, "height": 900})
    p1 = ctx1.new_page()
    p1.goto(s.api_url + "/symulator")
    load_example(p1)
    n = p1.locator(".sim-grid tbody tr").count()
    p1.get_by_label("Cena T3").fill("1234")
    p1.get_by_label("Cena T3").press("Enter")
    assert poll(lambda: any(o.get("id") == "T3" and o.get("price_eur") == 1234 for o in s.api("/api/sim/workspace").get("base", [])))
    p1.wait_for_selector("text=Zapisane na serwerze")
    ctx2 = browser.new_context(viewport={"width": 1280, "height": 900})                       # „inne urządzenie”: czysta przeglądarka
    p2 = ctx2.new_page()
    p2.goto(s.api_url + "/symulator")
    p2.wait_for_selector(".sim-grid tbody tr td.strong")
    assert p2.locator(".sim-grid tbody tr").count() == n                                        # od razu na zakładce „Zlecenia”
    assert p2.get_by_label("Cena T3").input_value() == "1234"                                   # razem z poprawką
    p2.reload()
    p2.wait_for_selector(".sim-grid tbody tr td.strong")
    # „Wyczyść” w jednej karcie czyści stan na serwerze
    p2.get_by_role("tab", name="1 · Dane").click()
    p2.get_by_role("button", name="Wyczyść").click()
    assert poll(lambda: not s.api("/api/sim/workspace").get("base"))
    ctx1.close()
    ctx2.close()


def test_simulator_tables_history_points_fx_and_ghosts(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    # kurs GBP zmieniony po wczytaniu ofert: ostrzeżenie i ponowne przeliczenie ze źródeł
    page.get_by_role("button", name="Koszty i ceny").click()
    page.get_by_label("Kurs: EUR za 1 GBP").fill("1.5")
    page.get_by_role("tab", name=re.compile("2 · Zlecenia")).click()
    page.wait_for_selector("text=Kurs walut zmieniony od wczytania ofert")
    page.get_by_role("button", name="Przelicz oferty ponownie").click()
    page.wait_for_selector("text=Kurs walut zmieniony od wczytania ofert", state="detached")
    # zapisana tabela: zapis z poprawką -> wyczyszczenie -> wczytanie
    page.get_by_label("Cena T3").fill("999")
    page.get_by_label("Cena T3").press("Enter")
    page.get_by_label("Nazwa tabeli").fill("Tydzień 42")
    page.get_by_role("button", name="Zapisz tabelę").click()
    page.wait_for_selector("text=Zapisano tabelę")
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_role("button", name="Wyczyść").click()
    page.get_by_text("Zapisane tabele zleceń (1)").click()
    page.get_by_role("button", name="Wczytaj", exact=True).click()
    page.wait_for_selector(".sim-grid tbody tr td.strong")
    assert page.get_by_label("Cena T3").input_value() == "999"
    # historia ofert: zapisana przy wczytaniu, cena zrealizowana do edycji
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_text("Historia ofert (").click()
    page.wait_for_selector(".sim-hist tbody tr td.nowrap")
    page.get_by_label(re.compile("Cena zrealizowana")).first.fill("777")
    page.get_by_role("button", name=re.compile("Zapisz zmiany")).click()
    page.wait_for_selector("text=Zapisano zmiany w historii")
    # punkty dodatkowe i szare trasy pozostałych wariantów
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.get_by_text("Start pojazdu i punkty dodatkowe").click()
    page.get_by_role("button", name="Dodaj punkt").click()
    page.get_by_label("Kod punktu 1").fill("00-001")
    page.get_by_role("button", name="Zastosuj punkty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    assert page.locator(".sim-detail .chain .stop").count() >= 3                              # start/załadunki/rozładunki + punkt
    if page.locator(".ranking tbody tr").count() > 1:
        page.wait_for_selector(".ghost-label")                                                # pozostałe warianty: szare, z numerem #
