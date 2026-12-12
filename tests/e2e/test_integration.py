"""Symulator (Streamlit) + Kalkulator (React) na wspólnej bazie: pula zleceń, wspólne dane, wysyłka wariantu, przyciski przełączania."""
from tests.e2e.conftest import poll


def test_calculator_pool_react_streamlit_workspace_and_back_buttons(make_stack, browser):
    s = make_stack(streamlit=True, seed=False)
    s.seed()
    ctx = browser.new_context(viewport={"width": 1650, "height": 1300})
    st = ctx.new_page()
    st.goto(s.st_url)
    st.wait_for_selector("textarea", timeout=60000)
    st.get_by_text("Ustal położenie kodów pocztowych przez internet").click()        # offline: bez czekania na usługi kodów
    st.get_by_role("button", name="Wczytaj przykład").click()
    st.wait_for_function("document.querySelector('textarea').value.length > 50")         # przykład wczytany do pola
    st.get_by_role("button", name="Szukaj doładunków").click()
    st.wait_for_selector("text=Sprawdź zlecenia", timeout=120000)
    pool = poll(lambda: s.api("/api/pool")["orders"], timeout=120)
    assert pool and len(pool) >= 2                                         # pula z wyszukiwania zapisana w bazie
    assert st.get_by_role("link", name="Otwórz Kalkulator").get_attribute("href") == s.api_url
    rx = ctx.new_page()
    rx.add_init_script("localStorage.setItem('ltl_vehicle','2')")           # WX 222 - bez tras
    rx.goto(s.api_url + "/")
    rx.get_by_role("button", name="Nowa trasa").click()
    rx.wait_for_function("document.body.innerText.includes('TR-')")
    rx.get_by_role("button", name="Dodaj zlecenie").first.click()
    rx.wait_for_selector(".pool-item")
    rx.locator(".pool-item").nth(0).locator("input").check()
    rx.locator(".pool-item").nth(1).locator("input").check()
    rx.get_by_role("button", name="Dodaj wybrane").click()
    assert poll(lambda: len(s.fleet(2)) == 1 and len(s.fleet(2)[0]["children"]) == 2)
    # wysłanie wariantu z Symulatora widoczne w Kalkulatorze (nowa trasa auta WX 111)
    st.get_by_role("tab", name="4 · Warianty i trasa").first.click()
    st.get_by_text("Wyślij ten wariant do Kalkulatora").first.click()
    st.get_by_role("button", name="Wyślij do Kalkulatora").click()                # domyślnie auto WX 111 (2 trasy -> 3)
    assert poll(lambda: len(s.fleet(1)) == 3, timeout=30)
    # przycisk powrotu do Symulatora w React prowadzi pod adres Streamlita (z formatem ustawień)
    rx.reload()
    rx.get_by_role("button", name="Symulator", exact=True).click()                           # Symulator w React; stąd link do pełnego (Streamlit)
    rx.get_by_role("link", name="Pełny Symulator (Streamlit)").click()
    rx.wait_for_url(s.st_url + "/**")
    assert "f=" in rx.url
    ctx.close()
