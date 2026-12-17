"""Symulator w React: parytet ze Streamlitem - filtry rankingu, przypinanie i „Ponów obliczenia”, ręczna zmiana składu wariantu (✏️),
zlecenia posiadane, krok po kroku, punkty pośrednie na mapie, zapisane rankingi i diagnostyka kodu pocztowego."""
import re
import time

from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example


def open_variants(p):
    p.get_by_role("tab", name="3 · Warianty").click()
    p.wait_for_selector(".ranking tbody tr", timeout=60000)


def until(p, fn, timeout=40):
    """Jak ``poll``, ale z obsługą zdarzeń przeglądarki w trakcie czekania (zdarzenia Playwrighta nie dochodzą podczas ``time.sleep``)."""
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        p.wait_for_timeout(300)
    return bool(fn())


def search_log(p):
    log: list = []
    p.on("response", lambda r: log.append(r) if r.url.endswith("/api/sim/search") and r.request.method == "POST" else None)
    return log


def test_ranking_filters_columns_steps_and_detail_messages(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_variants(page)
    rows = page.locator(".ranking tbody tr")
    n_all = rows.count()
    assert n_all >= 3
    assert page.locator(".best-banner").inner_text().startswith("🏆 Najlepszy wariant")
    # filtry: tekst, kod pocztowy i zleceniodawca; brak dopasowania = wszystkie warianty z komunikatem
    page.get_by_label("Szukaj w wariantach").fill("zzzz-nie-ma")
    page.wait_for_selector("text=Żaden wariant nie pasuje do filtra")
    assert rows.count() == n_all
    page.get_by_label("Szukaj w wariantach").fill("")
    page.get_by_label("Kod pocztowy w wariancie").fill("FR 77100")
    page.wait_for_selector("text=Widok:")
    n_code = rows.count()
    assert 1 <= n_code < n_all and all("T3" in r.inner_text() for r in rows.all())
    page.get_by_label("Kod pocztowy w wariancie").fill("")
    page.get_by_label("Filtr: zleceniodawca w wariancie").select_option("Kaspeda sp. z o.o.")
    page.wait_for_selector("text=Widok:")
    assert 1 <= rows.count() < n_all and all("T5" in r.inner_text() for r in rows.all())
    page.get_by_label("Zdejmij filtr Kaspeda sp. z o.o.").click()
    assert rows.count() == n_all
    # kolumny: domyślnie najważniejsze, po przełączeniu wszystkie
    heads = lambda: [h.inner_text().strip().casefold() for h in page.locator(".ranking thead th").all()]      # nagłówki są wyświetlane wielkimi literami (CSS)
    assert "trasa" in heads() and "zakończenie" in heads() and "liczba" not in heads()
    page.get_by_label("Pokaż wszystkie kolumny tabeli").check()
    assert "liczba" in heads() and "ładunek (t)" in heads()
    # szczegóły: koszty, harmonogram, trasa po drogach i tabela „krok po kroku”
    rows.first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    page.wait_for_selector("[data-testid=schedule-line]")
    assert "Harmonogram: wyjazd" in page.locator("[data-testid=schedule-line]").inner_text()
    assert page.get_by_text("Km pełne / puste").count() == 1 and "razem" in page.locator(".kpi", has_text="Km pełne / puste").inner_text()
    page.wait_for_selector("text=Trasa po drogach dla ciężarówek")
    steps = page.locator(".steps tbody tr")
    assert steps.count() >= 4 and steps.first.locator("td").first.inner_text() in ("1", "S")
    page.get_by_role("tab", name="Zlecenia w wariancie").click()
    assert page.locator(".orders-tab thead th", has_text="Kody do wyszukania").count() == 1
    page.get_by_role("tab", name="Przebieg krok po kroku").click()


def test_pin_recompute_and_manual_variant_edit_survive_refresh(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    log = search_log(page)
    open_variants(page)
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".variant-editor tbody tr")
    ids = [r.locator("td").nth(2).inner_text() for r in page.locator(".variant-editor tbody tr").all()]
    assert len(ids) >= 2
    keep = ids[0]
    # przypięcie: ostrzeżenie do czasu „Ponów obliczenia”, potem zlecenie jest w każdym wariancie
    page.get_by_label(f"Zafixuj {keep}").check()
    page.wait_for_selector("text=Zmieniono zafixowane zlecenia")
    page.get_by_role("button", name="Ponów obliczenia").click()
    assert until(page, lambda: bool(log) and log[-1].json().get("fixed_applied") == [keep], 60)
    page.wait_for_selector(".ranking tbody tr")
    assert all(keep in r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all())
    page.wait_for_selector("text=Obowiązkowe (zafixowane) zlecenia")
    # przypięte nie da się usunąć z wariantu, dopóki nie zostanie odpięte
    page.locator(".ranking tbody tr").first.click()
    page.get_by_label(f"Usuń {keep} z wariantu").check()
    page.get_by_role("button", name="Zapisz zmiany w wariancie").click()
    page.wait_for_selector("text=najpierw odznacz zafixowanie")
    page.get_by_label(f"Usuń {keep} z wariantu").uncheck()
    # dodanie zlecenia zmienia wariant w miejscu i oznacza go ✏️; ranking nie jest przestawiany
    ids = [r.locator("td").nth(2).inner_text() for r in page.locator(".variant-editor tbody tr").all()]
    extra = next(i for i in ("T3", "T4", "T5") if i not in ids)
    before = [r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all()]
    page.get_by_label("Dodaj zlecenie do wariantu").select_option(extra)
    page.get_by_role("button", name="Zapisz zmiany w wariancie").click()
    page.wait_for_selector(".ranking tbody tr:has-text('✏️')")
    after = [r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all()]
    assert len(after) <= len(before) and sum("✏️" in a for a in after) == 1 and extra in next(a for a in after if "✏️" in a)
    assert page.locator(".sim-detail h3", has_text="✏️").count() == 1
    # po odświeżeniu strony ręczny wariant i przypięcie wracają (stan roboczy na serwerze)
    assert poll(lambda: any(m.get("kind") == "ltl" for m in s.api("/api/sim/workspace").get("manual", [])), timeout=20)
    assert s.api("/api/sim/workspace")["fixedApplied"] == [keep]
    page.reload()
    page.wait_for_selector(".sim-layout")
    open_variants(page)
    assert page.locator(".ranking tbody tr:has-text('✏️')").count() == 1
    # odpięcie i ponowienie obliczeń zwalnia zlecenie
    page.locator(".ranking tbody tr").first.click()
    page.get_by_label(f"Zafixuj {keep}").uncheck()
    page.get_by_role("button", name="Ponów obliczenia").click()
    assert until(page, lambda: log[-1].json().get("fixed_applied") == [], 60)


def test_owned_orders_are_mandatory_in_every_variant(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    log = search_log(page)
    open_variants(page)
    page.get_by_text("Start pojazdu i punkty dodatkowe").click()
    page.get_by_role("button", name="Dodaj zlecenie posiadane").click()
    page.get_by_label("Zleceniodawca posiadanego 1").fill("Nasz klient")
    page.get_by_label("Kod załadunku posiadanego 1").fill("77140")
    page.get_by_label("Kraj załadunku posiadanego 1").fill("FR")
    page.get_by_label("Kraj rozładunku posiadanego 1").fill("GB")
    page.get_by_label("Kod rozładunku posiadanego 1").fill("G1 1")
    page.get_by_label("LDM posiadanego 1").fill("2")
    page.get_by_label("Waga posiadanego 1").fill("1")
    page.get_by_label("Cena posiadanego 1").fill("700")
    page.get_by_role("button", name="Zastosuj punkty").click()
    assert until(page, lambda: bool(log) and log[-1].json().get("forced") == ["O1"], 60)
    page.wait_for_selector(".ranking tbody tr")
    assert all("O1" in r.locator("td").nth(1).inner_text() for r in page.locator(".ranking tbody tr").all())
    assert page.locator(".best-banner").inner_text().count("O1") == 1
    # zlecenie posiadane jest obowiązkowe: przypięcie jest zaznaczone i zablokowane, a w puli Kalkulatora jest jego numer
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".variant-editor tbody tr")
    assert page.get_by_label("Zafixuj O1").is_checked() and page.get_by_label("Zafixuj O1").is_disabled()
    assert "O1" in {o["id"] for o in s.api("/api/pool")["orders"]}
    # po odświeżeniu zlecenie posiadane zostaje (stan roboczy na serwerze)
    page.reload()
    page.wait_for_selector(".sim-layout")
    open_variants(page)
    assert page.locator(".ranking tbody tr").first.locator("td").nth(1).inner_text().count("O1") == 1


def test_route_via_on_map_saved_rankings_and_postal_check(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_variants(page)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail path[stroke-width='18']", state="attached")                # niewidoczna, gruba linia do łapania (jak w edytorze trasy w Kalkulatorze)
    page.wait_for_selector("text=Trasa po drogach dla ciężarówek")                                   # komunikaty nad mapą już są: układ strony się nie przesunie
    details = []
    page.on("response", lambda r: details.append(r) if r.url.endswith("/detail") and r.request.method == "POST" else None)
    km_before = page.locator(".kpi", has_text="Km pełne / puste").inner_text()
    # przeciągnięcie fragmentu linii na mapie dodaje punkt pośredni i przelicza trasę
    page.locator(".sim-detail .leaflet-container").scroll_into_view_if_needed()
    page.evaluate("() => document.querySelector('.sim-detail .leaflet-container').scrollIntoView({block: 'center'})")        # mapa musi być w całości w oknie
    page.wait_for_timeout(500)
    xy = page.evaluate("""() => { const els = [...document.querySelectorAll(".sim-detail path[stroke-width='18']")];
                           const el = els.sort((a, b) => b.getTotalLength() - a.getTotalLength())[0];       // najdłuższy odcinek (są też zerowe: dwa załadunki w tym samym miejscu)
                           const pt = el.getPointAtLength(el.getTotalLength() / 2); const m = el.getScreenCTM();
                           return {x: pt.x * m.a + pt.y * m.c + m.e, y: pt.x * m.b + pt.y * m.d + m.f}; }""")
    page.mouse.move(xy["x"], xy["y"])
    page.mouse.down()
    page.mouse.move(xy["x"] + 40, xy["y"] + 40, steps=6)
    page.mouse.up()
    assert until(page, lambda: any(d.request.post_data and '"add_via"' in d.request.post_data for d in details), 30)
    page.wait_for_selector("text=Punkty pośrednie: 1")
    assert poll(lambda: len(s.api("/api/sim/workspace").get("vias", {})) == 1, timeout=20)
    assert page.locator(".sim-detail .via-dot").count() == 1
    page.get_by_role("button", name="Przelicz trasę ponownie").click()
    assert until(page, lambda: any('"recalc":true' in (d.request.post_data or "") for d in details), 30)
    page.get_by_role("button", name=re.compile("Usuń punkty pośrednie")).click()
    page.wait_for_selector("text=Punkty pośrednie: 1", state="detached")
    assert poll(lambda: s.api("/api/sim/workspace").get("vias") == {}, timeout=20)
    # zapisane rankingi
    page.get_by_text("Zapisz ranking pod nazwą").click()
    page.get_by_label("Nazwa rankingu").fill("Tydzień 41")
    page.get_by_role("button", name="Zapisz ranking").click()
    page.wait_for_selector(".saved-rankings select option:has-text('Tydzień 41')", state="attached")
    assert s.api("/api/sim/rankings")["rankings"][0]["name"] == "Tydzień 41"
    page.get_by_label("Nazwa rankingu").fill("Tydzień 41")
    page.get_by_role("button", name="Zapisz ranking").click()                               # ta sama nazwa bez „Nadpisz”: ostrzeżenie, nic nie ginie
    page.wait_for_selector("text=już istnieje")
    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="Usuń ten ranking").click()
    assert poll(lambda: s.api("/api/sim/rankings")["rankings"] == [], timeout=20)
    # diagnostyka kodu pocztowego w zakładce Dane
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_text("Sprawdź kod pocztowy").click()
    page.get_by_label("Kod pocztowy do sprawdzenia").fill("62-800")
    page.get_by_role("button", name="Sprawdź", exact=True).click()
    page.wait_for_selector("[aria-label='Wynik diagnostyki kodu']")
    assert "62-800" in page.locator("[aria-label='Wynik diagnostyki kodu']").inner_text()


def test_real_timocom_paste_in_react_matches_the_parser_and_quality_rules(make_stack, page):
    """Prawdziwa wklejka z Timocom (85 ofert): wszystkie rozpoznane, powtórzenia zwinięte (56), ciężkie oferty zaznaczone, a Symulator pokazuje te same liczby co Streamlit."""
    from pathlib import Path
    txt = (Path(__file__).resolve().parent.parent / "data" / "timocom_wklejka_85.txt").read_text(encoding="utf-8")
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    page.wait_for_selector(".sim-layout")
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_label("Ustal położenie kodów pocztowych przez internet").uncheck()
    page.get_by_label("Wklejone oferty").fill(txt)
    page.get_by_role("button", name="Szukaj doładunków").click()
    page.wait_for_selector(".sim-grid tbody tr")
    page.get_by_role("tab", name="2 · Zlecenia (7/56)").wait_for()                 # 56 różnych ofert, 7 spełnia warunki floty (reszta: chłodnie, FTL bez ceny, kabotaż…)
    assert page.locator(".sim-grid tbody tr").count() == 56
    assert page.locator(".heavy-cell").count() >= 3 and page.locator(".warn-cell").count() == 0   # ciężkie (t/LDM) zaznaczone; żadnego „rozładunku przed załadunkiem” (parser czyta układ poprawnie)
    assert s.api("/api/sim/history/count")["total"] == 56                                           # historia dostaje oferty bez powtórzeń
    page.get_by_role("tab", name=re.compile(r"4 · Warianty FTL")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    assert page.locator(".ranking tbody tr").count() >= 1


def test_ranking_sorts_by_clicking_a_column_header_like_the_streamlit_table(make_stack, page):
    """Parytet: tabele Streamlita sortuje się klikiem w nagłówek. Liczby od pierwszego kliknięcia malejąco, drugie kliknięcie rosnąco, trzecie wraca do kolejności rankingu."""
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    heads = [h.inner_text().strip().casefold().replace(" ▲", "").replace(" ▼", "") for h in page.locator(".ranking thead th").all()]
    col = heads.index("dni") + 1
    values = lambda: [float(c.inner_text().replace(",", ".").replace(" ", "")) for c in page.locator(f".ranking tbody tr td:nth-child({col})").all()]
    original = values()
    header = page.locator(".ranking thead th").nth(col - 1)
    header.click()
    desc = values()
    assert desc == sorted(original, reverse=True) and header.get_attribute("aria-sort") == "descending"
    header.click()
    assert values() == sorted(original) and header.get_attribute("aria-sort") == "ascending"
    header.click()
    assert values() == original and header.get_attribute("aria-sort") == "none"          # trzecie kliknięcie: kolejność rankingu


def test_order_can_be_deleted_from_the_table_for_good_or_only_from_the_search(make_stack, page):
    """Parytet z edytorem Streamlita (usunięcie wiersza): „Usuń z tabeli” kasuje zlecenie z wczytanych ofert po potwierdzeniu, „Usuń z wyszukiwania” jest odwracalne."""
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    n = page.locator(".sim-grid tbody tr").count()
    page.once("dialog", lambda d: d.dismiss())                                           # odmowa: nic się nie dzieje
    page.get_by_label("Usuń T3 z tabeli").click()
    assert page.locator(".sim-grid tbody tr").count() == n
    page.once("dialog", lambda d: d.accept())
    page.get_by_label("Usuń T3 z tabeli").click()
    page.wait_for_function(f"document.querySelectorAll('.sim-grid tbody tr').length === {n - 1}")
    assert page.get_by_label("Cena T3").count() == 0 and page.get_by_text("Usunięte z wyszukiwania").count() == 0          # zniknęło z tabeli, nie trafiło na listę do przywrócenia
    page.get_by_label("Usuń T4 z wyszukiwania").click()                                    # to jest odwracalne
    page.wait_for_selector("text=Usunięte z wyszukiwania: T4")
    page.get_by_role("button", name="Przywróć wszystkie").first.click()
    page.wait_for_function(f"document.querySelectorAll('.sim-grid tbody tr').length === {n - 1}")
