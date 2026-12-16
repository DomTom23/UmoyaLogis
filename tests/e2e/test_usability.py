"""Użyteczność Kalkulatora (przegląd): menu wiersza, gotowe widoki tabeli, założenia kosztów, panel tras w ofertach, nazwy kontrolek."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_offers_compare import seed_pool


def _open(page, s):
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")


def test_row_menu_stays_in_view_and_closes_with_esc_or_click_outside(make_stack, page):
    s = make_stack()
    _open(page, s)
    btn = page.locator("tr.row-route").first.get_by_title("Więcej")
    btn.click()
    menu = page.get_by_role("menu", name="Akcje trasy")
    menu.wait_for()
    box, vw = menu.bounding_box(), page.viewport_size["width"]
    assert box["x"] >= 0 and box["x"] + box["width"] <= vw                                    # nie ucięte przez tabelę z przewijaniem
    assert page.get_by_role("button", name="Edytuj przebieg trasy (drogi na mapie)").is_visible()
    page.keyboard.press("Escape")
    menu.wait_for(state="hidden")                                                             # Esc zamyka (nie zamyka przy tym szuflady ani okien)
    btn.click()
    menu.wait_for()
    page.mouse.click(700, 150)                                                                # kliknięcie poza menu (także dotyk: bez „mouseleave”)
    menu.wait_for(state="hidden")
    btn.click()
    page.get_by_role("button", name="Szczegóły i koszty").click()                              # wybór pozycji zamyka menu i działa
    page.wait_for_selector("text=Koszty liczone ze stawek")
    assert menu.count() == 0


def test_whole_table_fits_and_ready_made_views_work(make_stack, page):
    s = make_stack()
    _open(page, s)
    wrap = page.locator(".table-scroll")
    inside = lambda th: (lambda b, w: b["x"] >= w["x"] - 1 and b["x"] + b["width"] <= w["x"] + w["width"] + 1)(th.bounding_box(), wrap.bounding_box())
    assert wrap.evaluate("e => e.scrollWidth <= e.clientWidth + 1")                                   # cała tabela (wszystkie kolumny) mieści się w oknie bez przewijania w bok
    for name in ("Marża", "Koszt", "Fracht", "Płatność", "Prom"):
        assert inside(page.get_by_role("columnheader", name=re.compile(name, re.I)))
    page.locator("select[title^='Zapisane widoki']").select_option(label="Marża i koszty")
    for name in ("Marża", "Koszt", "Fracht"):
        assert poll(lambda n=name: inside(page.get_by_role("columnheader", name=re.compile(n, re.I))))
    assert page.get_by_role("columnheader", name=re.compile("Płatność", re.I)).count() == 0
    cost_col = [i for i, h in enumerate(page.locator("thead tr.h-labels th").all_inner_texts()) if "KOSZT (" in h.upper()][0]          # koszty widać także w wierszach zleceń
    child = page.locator("tr.row-child").first.locator("td").nth(cost_col).inner_text()
    assert child.strip() not in ("", "—") and re.search(r"\d", child)
    assert "udział wg km zlecenia" in page.get_by_role("columnheader", name=re.compile("Koszt \\(", re.I)).get_attribute("title")
    page.locator("select[title^='Zapisane widoki']").select_option(label="Płatności")
    assert poll(lambda: inside(page.get_by_role("columnheader", name=re.compile("Płatność", re.I))))
    assert page.get_by_role("button", name="Usuń", exact=True).count() == 0                        # gotowego widoku nie da się usunąć ani ustawić jako startowego
    page.locator("select[title^='Zapisane widoki']").select_option(index=0)
    assert poll(lambda: inside(page.get_by_role("columnheader", name=re.compile("Marża", re.I))))


def test_drawer_summary_shows_cost_rates_and_start_source(make_stack, page):
    s = make_stack()
    _open(page, s)
    page.locator("tr.row-route").nth(1).get_by_title("Szczegóły trasy").click()                   # druga trasa auta
    box = page.locator("text=Koszty liczone ze stawek")
    box.wait_for()
    txt = page.locator("p:has-text('Koszty liczone ze stawek')").inner_text()
    assert "1,7 €/l" in txt and "300 €" in txt and "65 km/h" in txt and "Koszty…" in txt
    assert "Start trasy: koniec poprzedniej trasy auta" in page.locator("p:has-text('Start trasy:')").inner_text()
    page.get_by_role("button", name="Ustawienia").click()                                          # bez imienia praca osobista jest niedostępna - przycisk mówi dlaczego
    assert page.get_by_role("button", name=re.compile("Kopiuj do pracy osobistej")).is_disabled()
    page.wait_for_selector("text=Wpisz swoje imię w pasku u góry")


def test_offers_side_panel_lists_every_route_card_and_pluralizes(make_stack, page):
    s = make_stack()
    seed_pool(s)
    _open(page, s)
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-routes .route-card")
    panel, cards = page.locator(".offers-routes").bounding_box(), page.locator(".offers-routes .route-card")
    for i in range(cards.count()):
        b = cards.nth(i).bounding_box()
        assert b["y"] + b["height"] <= panel["y"] + panel["height"] + 1                          # żadna karta nie jest ucięta u dołu panelu
    sub = page.locator(".offers-routes .route-card").last.inner_text()
    assert "1 zlecenie" in sub and "1 zleceń" not in sub
    assert re.search(r"2 zlecenia", page.locator(".offers-bar select").inner_text())


def test_interactive_controls_have_accessible_names(make_stack, page):
    s = make_stack()
    _open(page, s)
    unnamed = page.evaluate("""[...document.querySelectorAll('button, a, input, select, textarea')].filter(e => {
        const n = (e.getAttribute('aria-label') || e.title || e.innerText || e.placeholder || (e.labels && e.labels[0] ? e.labels[0].innerText : '') || '').trim();
        return !n && e.offsetParent !== null && e.type !== 'hidden';
    }).map(e => e.outerHTML.slice(0, 120))""")
    assert unnamed == [], unnamed                                                                   # np. strzałki rozwijania tras i pola edycji w komórkach
    page.locator("tr.row-child").first.locator("td").nth(3).locator(".editable").click()
    assert page.locator(".cell-input").get_attribute("aria-label").startswith("Zleceniodawca, zlecenie ")
    page.keyboard.press("Escape")
    chev = page.locator("tr.row-route button.chev").first                                           # strzałka trasy roboczej rozwija jej warianty
    assert chev.get_attribute("aria-label").startswith("Zwiń warianty trasy") and chev.get_attribute("aria-expanded") == "true"
    sec = page.locator("tbody.sec-head button.chev").first                                          # strzałki sekcji (Robocze / W trakcie / Zakończone) też mają nazwy
    assert sec.get_attribute("aria-label").startswith("Zwiń sekcję Robocze") and sec.get_attribute("aria-expanded") == "true"
