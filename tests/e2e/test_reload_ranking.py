"""Odświeżenie strony (F5) w Symulatorze: ranking wariantów nie znika i nie jest liczony od nowa, jeśli dane i ustawienia się nie zmieniły."""
from tests.e2e.test_simulator import load_example


def _hold(page, held):
    """Wstrzymuje odpowiedzi analizy i wyszukiwania (żądania wychodzą, ale nie dostają odpowiedzi, dopóki ich nie zwolnimy)."""
    page.route("**/api/sim/analyze", lambda route: held.append(route))
    page.route("**/api/sim/search", lambda route: held.append(route))


def _release(page, held):
    for route in held:
        route.continue_()
    held.clear()
    page.unroute("**/api/sim/analyze")
    page.unroute("**/api/sim/search")


def test_ranking_is_shown_at_once_after_reload_and_confirmed_by_the_server(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    before = page.locator(".ranking tbody tr").first.inner_text()
    n_rows = page.locator(".ranking tbody tr").count()
    # odświeżenie z wstrzymanymi odpowiedziami serwera: ranking jest od razu z migawki karty (nie ma pustego ekranu ani „Szukanie…”)
    held: list = []
    _hold(page, held)
    page.reload()
    page.wait_for_selector(".ranking tbody tr", timeout=15000)
    assert page.locator(".ranking tbody tr").count() == n_rows and page.locator(".ranking tbody tr").first.inner_text() == before
    assert page.locator("text=Najpierw wczytaj oferty").count() == 0 and page.locator("text=Szukanie najlepszych doładunków").count() == 0
    page.wait_for_timeout(300)
    assert held, "serwer i tak jest pytany o analizę (migawka to tylko podgląd do czasu odpowiedzi)"
    # po odpowiedzi serwera ranking zostaje ten sam (te same dane = wynik z pamięci serwera, ta sama kolejność) i da się go otworzyć
    _release(page, held)
    page.wait_for_function("() => !document.querySelector('.sim-main')?.innerText.includes('przeliczanie')", timeout=60000)
    page.wait_for_timeout(500)
    assert page.locator(".ranking tbody tr").first.inner_text() == before
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container", timeout=30000)
    assert s.api("/api/sim/settings")                                             # serwer żyje i odpowiada


def test_snapshot_is_ignored_when_the_data_changed(make_stack, page):
    """Po zmianie danych migawka rankingu nie pasuje: zamiast starego rankingu jest komunikat o liczeniu, a wynik pochodzi dopiero od serwera."""
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)                       # migawka rankingu dla pełnych danych
    page.get_by_role("tab", name="2 · Zlecenia").click()
    first_id = page.locator(".sim-grid tbody tr").first.locator("td").first.inner_text().split()[0]
    page.get_by_label(f"Usuń {first_id} z wyszukiwania").click()                      # dane się zmieniają, ale rankingu nikt nie liczy (jesteśmy w zleceniach)
    page.wait_for_selector("text=Usunięte z wyszukiwania")
    page.wait_for_timeout(1200)                                                      # zapis stanu roboczego jest odroczony o 700 ms
    page.reload()
    page.wait_for_selector(".sim-grid tbody tr", timeout=30000)
    held: list = []
    page.route("**/api/sim/search", lambda route: held.append(route))
    page.get_by_role("tab", name="3 · Warianty").click()
    page.wait_for_selector("text=Szukanie najlepszych doładunków", timeout=15000)       # stara migawka (bez usunięcia) nie jest pokazywana
    assert page.locator(".ranking tbody tr").count() == 0
    for route in held:
        route.continue_()
    page.unroute("**/api/sim/search")
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
