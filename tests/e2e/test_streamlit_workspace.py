"""Symulator w Streamlicie (8501): F5 nie kasuje danych, tabela zleceń wariantu z przypinaniem i „Ponów obliczenia” w prawdziwej przeglądarce."""
from tests.e2e.conftest import poll


def _open_variants(st):
    st.get_by_role("tab", name="Warianty i trasa").click()
    st.wait_for_selector("text=Najlepsze doładunki i trasa", timeout=120000)


def test_streamlit_refresh_keeps_data_and_variant_table_is_editable(make_stack, browser):
    s = make_stack(streamlit=True, seed=False)
    s.seed()
    ctx = browser.new_context(viewport={"width": 1500, "height": 1300})
    st = ctx.new_page()
    errors: list[str] = []
    st.on("pageerror", lambda e: errors.append(str(e)))
    st.goto(s.st_url)
    st.wait_for_selector("textarea", timeout=60000)
    st.get_by_text("Ustal położenie kodów pocztowych przez internet").click()                 # offline: bez czekania na usługi kodów
    st.get_by_role("button", name="Wczytaj przykład").click()
    st.wait_for_function("document.querySelector('textarea').value.length > 50")
    st.get_by_role("button", name="Szukaj doładunków").click()
    st.wait_for_selector("text=Sprawdź zlecenia", timeout=120000)
    assert poll(lambda: "w=" in st.url, timeout=30)                                          # adres ma znacznik stanu roboczego
    # ranking: pasek „Ponów obliczenia”, tabela zleceń wariantu z kolumnami 📌 i „Usuń”, pole „Dodaj”
    _open_variants(st)
    st.get_by_role("button", name="Ponów obliczenia").first.wait_for()
    st.get_by_text("Zlecenia w wariancie - edycja").first.wait_for()
    st.get_by_text("➕ Dodaj zlecenia z wyszukiwania do tego wariantu").first.wait_for()
    st.get_by_role("button", name="Zapisz zmiany w wariancie").first.wait_for()
    st.screenshot(path="/tmp/claude-0/s/666906173374/scratchpad/st_variants.png", full_page=False)
    # F5: ten sam adres, nowa sesja Streamlita - zlecenia wracają
    url = st.url
    st.reload()
    st.get_by_text("Przywrócono dane po odświeżeniu strony.").first.wait_for(timeout=120000)                       # powiadomienie widoczne na każdej zakładce
    st.wait_for_selector("text=Najlepsze doładunki i trasa", timeout=120000)                                    # wracamy na tę samą zakładkę (Warianty i trasa)
    st.get_by_role("button", name="Ponów obliczenia").first.wait_for()
    assert st.url == url
    # nowa karta bez znacznika: czysty widok
    other = ctx.new_page()
    other.goto(s.st_url)
    other.wait_for_selector("textarea", timeout=60000)
    assert other.get_by_text("Przywrócono dane po odświeżeniu strony.").count() == 0
    assert poll(lambda: "w=" in other.url and "w=" in st.url and other.url.split("w=")[1][:12] != st.url.split("w=")[1][:12], timeout=30)       # każda karta ma własny znacznik
    assert not errors, errors
