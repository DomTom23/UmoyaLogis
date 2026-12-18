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
    page.wait_for_selector("text=Brak zleceń spełniających filtr", state="detached")      # filtr stosuje się po krótkiej przerwie w pisaniu (DebouncedInput)
    first_id = re.match(r"[A-Za-z]+\d+", page.locator(".sim-grid tbody tr").first.locator("td").first.inner_text()).group(0)
    page.get_by_label(f"Usuń {first_id} z wyszukiwania").click()
    page.wait_for_selector("text=Usunięte z wyszukiwania")
    page.get_by_role("button", name="Przywróć wszystkie").click()
    page.wait_for_selector("text=Usunięte z wyszukiwania", state="detached")

    # ranking wariantów po drogach (atrapa Valhalli), mapa i wysyłka do Kalkulatora
    searches: list = []
    page.on("response", lambda r: searches.append(r) if r.url.endswith("/api/sim/search") and r.request.method == "POST" else None)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.get_by_text("Start pojazdu i punkty dodatkowe").click()                       # punkt początkowy wariantów (opcjonalny) - przechodzi do Kalkulatora
    page.get_by_label("Kraj startu").fill("PL")
    page.get_by_label("Kod pocztowy startu").fill("62-800")
    page.get_by_label("Kod pocztowy startu").press("Enter")
    assert poll(lambda: bool(searches) and any(x["kind"] == "S" for x in searches[-1].json()["ltl"]["variants"][0]["stops"]), timeout=40)
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    assert page.locator(".sim-detail .chain .stop").count() >= 2
    n_routes = len(s.fleet())
    page.get_by_role("button", name="Wyślij do Kalkulatora").click()
    page.get_by_role("dialog").get_by_role("button", name="Wyślij").click()
    assert poll(lambda: len(s.fleet()) == n_routes + 1, timeout=30)
    # kolejność przystanków z wariantu Symulatora (np. załadunek A, B, rozładunek B, A) zostaje w Kalkulatorze
    want = [(x["kind"], x["order_id"]) for x in searches[-1].json()["ltl"]["variants"][0]["stops"] if x["kind"] in ("L", "U")]
    got = s.api(f"/api/variants/{s.fleet()[-1]['variant_id']}/stops")["stops"]
    assert [(x["kind"], x["order_id"]) for x in got if x["kind"] in ("L", "U")] == want
    # ten sam punkt początkowy co w wariancie Symulatora: własny start trasy w Kalkulatorze (a nie koniec poprzedniej trasy ani baza auta)
    origin = next(x for x in searches[-1].json()["ltl"]["variants"][0]["stops"] if x["kind"] == "S")
    st = s.api(f"/api/variants/{s.fleet()[-1]['variant_id']}/stops")["start"]
    assert st["source"] == "own" and st["country"] == origin["country"].upper() and st["postal"] == origin["postal"]
    # w oknie wysyłki można tego nie przenosić: wtedy start liczy Kalkulator
    page.get_by_role("button", name="Wyślij do Kalkulatora").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label(re.compile("Przenieś punkt początkowy")).uncheck()
    dialog.get_by_role("button", name="Wyślij").click()
    assert poll(lambda: len(s.fleet()) == n_routes + 2, timeout=30)
    assert s.api(f"/api/variants/{s.fleet()[-1]['variant_id']}/stops")["start"]["source"] != "own"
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
        p.get_by_role("button", name="Znajdź na Trans.eu").click()                       # okno kryteriów też mieści się na wąskim ekranie
        p.wait_for_selector("[role=dialog]")
        p.wait_for_timeout(300)
        problems.extend(f"{w}px okno Trans.eu: {x}" for x in p.evaluate(OVERFLOW_JS))
        p.keyboard.press("Escape")
        p.wait_for_selector("[role=dialog]", state="detached")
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
    # oferty w GBP wczytane przy kursie 1,16: po zmianie kursu ceny przeliczają się same (bez ponownego wczytania), ręczna poprawka zostaje
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()
    page.get_by_placeholder("Wklej tutaj skopiowane oferty").fill(
        "DE 20095 Hamburg\tFR 75001 Paris\t10.12\t5,00\t3,50\t1050 km\t1 000 GBP\tFirma X\n"
        "DE 10115 Berlin\tFR 77140 Nemours\t10.12\t5,00\t3,50\t950 km\t2 000 GBP\tFirma Y\n")
    page.get_by_role("button", name="Dopisz do wczytanych").click()
    page.wait_for_selector(".sim-grid tbody tr td.strong")
    gbp = lambda: [r for r in s.api("/api/sim/workspace").get("base", []) if r.get("price_cur") == "GBP"]
    assert poll(lambda: len(gbp()) == 2 and sorted(r["price_eur"] for r in gbp()) == [1160.0, 2320.0])
    hand_id = sorted(gbp(), key=lambda r: r["price_orig"])[1]["id"]
    page.get_by_label(f"Cena {hand_id}").fill("2500")                                    # ręczna poprawka drugiej oferty
    page.get_by_label(f"Cena {hand_id}").press("Enter")
    page.get_by_role("button", name="Koszty i ceny").click()
    page.get_by_label("Kursy walut z NBP").uncheck()                                    # kursy wpisane ręcznie (przy kursach z NBP pola są wyszarzone)
    page.get_by_label("Kurs: EUR za 1 GBP").fill("1.5")
    page.get_by_role("tab", name=re.compile("2 · Zlecenia")).click()
    assert poll(lambda: sorted(r["price_eur"] for r in gbp()) == [1500.0, 2500.0], timeout=20)     # 1000 GBP x 1,5; poprawiona ręcznie bez zmian
    first_id = sorted(gbp(), key=lambda r: r["price_orig"])[0]["id"]
    assert page.get_by_label(f"Cena {first_id}").input_value() == "1500"
    assert page.locator("text=Kurs walut zmieniony od wczytania ofert").count() == 0           # nie ma już ostrzeżenia - nic nie trzeba klikać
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
    page.get_by_role("button", name="Dodaj punkt", exact=True).click()
    page.get_by_label("Kod punktu 1").fill("00-001")
    page.get_by_role("button", name="Zastosuj punkty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    assert page.locator(".sim-detail .chain .stop").count() >= 3                              # start/załadunki/rozładunki + punkt
    if page.locator(".ranking tbody tr").count() > 1:
        page.wait_for_selector(".ghost-label")                                                # pozostałe warianty: szare, z numerem #


def test_simulator_find_on_transeu_copy_criteria_and_open_link(make_stack, browser):
    """„Znajdź na Trans.eu”: kryteria do skopiowania (schowek) i - po ustawieniu szablonu przez administratora - otwarcie wyszukiwania."""
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
    seen = []
    ctx.route("https://transeu.example.test/**", lambda route: (seen.append(route.request.url), route.fulfill(status=200, body="ok", content_type="text/html")))
    p = ctx.new_page()
    p.goto(s.api_url + "/symulator")
    load_example(p)
    p.get_by_role("tab", name=re.compile("2 · Zlecenia")).wait_for()
    # wiersz zlecenia: okno z kryteriami; bez szablonu adresu nie ma przycisku otwierającego
    p.get_by_label("Znajdź T1 na Trans.eu").click()
    dlg = p.get_by_role("dialog", name="Znajdź na Trans.eu")
    dlg.wait_for()
    assert dlg.get_by_text("Otwórz na Trans.eu").count() == 0
    dlg.get_by_label("Kopiuj kody T1").click()
    p.wait_for_selector("text=Skopiowano kody")
    assert p.evaluate("navigator.clipboard.readText()") == "FR 77140 → GB G1 1"
    dlg.get_by_label("Kopiuj załadunek T1").click()
    assert p.evaluate("navigator.clipboard.readText()") == "FR 77140 Nemours"
    dlg.get_by_text("Szerzej: tylko początek kodu").click()                                 # okolica zamiast jednego punktu
    dlg.get_by_label("Kopiuj kody T1").click()
    assert p.evaluate("navigator.clipboard.readText()") == "FR 77 → GB G1"
    p.keyboard.press("Escape")                                                              # Esc zamyka okno
    p.wait_for_selector("[role=dialog]", state="detached")
    # administrator ustawia szablon adresu (pole w „Techniczne”): przycisk otwiera wyszukiwanie z podstawionymi wartościami
    p.get_by_role("button", name="Techniczne (administrator)").click()
    p.get_by_label("Adres wyszukiwania na Trans.eu").fill("https://transeu.example.test/s?lc={from_country}&lp={from_postal}&uc={to_country}&up={to_postal}")
    assert poll(lambda: "transeu.example.test" in str(s.api("/api/sim/settings")["values"]["s_transeu_url"]))
    p.get_by_role("tab", name="3 · Warianty").click()
    p.wait_for_selector(".ranking tbody tr", timeout=60000)
    p.locator(".ranking tbody tr").first.click()
    p.get_by_role("button", name="Znajdź na Trans.eu").click()                               # kryteria wszystkich zleceń wariantu
    dlg = p.get_by_role("dialog", name="Znajdź na Trans.eu")
    assert dlg.locator(".tr-card").count() >= 2
    with ctx.expect_page() as popup:
        dlg.get_by_role("button", name="Otwórz na Trans.eu").first.click()
    popup.value.wait_for_load_state()
    assert popup.value.url.startswith("https://transeu.example.test/s?lc=") and "&up=" in popup.value.url
    dlg.get_by_role("button", name=re.compile("Kopiuj wszystkie")).click()
    lines = p.evaluate("navigator.clipboard.readText()").split("\n")
    assert len(lines) >= 2 and all("→" in x and "·" in x for x in lines)
    ctx.close()


def test_simulator_transeu_copy_works_on_plain_http(make_stack, browser):
    """Serwer biurowy jest po zwykłym http (adres IP): tam nie ma ``navigator.clipboard`` - kopiowanie musi działać przez wersję zapasową."""
    s = make_stack()
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
    ctx.add_init_script("Object.defineProperty(window, 'isSecureContext', { value: false })")
    p = ctx.new_page()
    p.goto(s.api_url + "/symulator")
    load_example(p)
    p.get_by_label("Znajdź T1 na Trans.eu").click()
    p.get_by_label("Kopiuj kody T1").click()
    p.wait_for_selector("text=Skopiowano kody")
    assert p.evaluate("navigator.clipboard.readText()") == "FR 77140 → GB G1 1"
    ctx.close()
