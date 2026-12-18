"""Symulator Tras LTL - aplikacja Streamlit.  Uruchomienie: streamlit run app.py

To jest Symulator (calculator.py - wyszukiwanie doładunków). Kalkulator (auta, trasy, warianty) to osobna aplikacja
w React z API (api/app.py, katalog web/), uruchamiana na porcie 8502; logowanie kontami jest wspólne."""
from __future__ import annotations

import os
from urllib.parse import quote

import streamlit as st

from ltl import resources
from ltl.accounts import COOKIE, Accounts
from ltl.ui import current_app_url, inject_css, workspace_url

st.set_page_config(page_title="Symulator Tras LTL", page_icon="🚛", layout="wide")
inject_css()

# logowanie: konta użytkowników (wspólne z Kalkulatorem - ciasteczko sesji obejmuje oba porty tego samego serwera)
_acc = Accounts(resources.store())
_mode = _acc.mode()
_user = _acc.user_for_token(st.context.cookies.get(COOKIE)) if _mode == "login" else None
if _mode == "setup" or (_mode == "login" and _user is None):
    st.title("🚛 Symulator Tras LTL")
    _ws = workspace_url()
    if _mode == "setup":
        st.info("Nie ma jeszcze żadnego konta. Utwórz konto administratora (potrzebne jest hasło serwera z pliku .env).")
        st.link_button("Utwórz konto administratora", f"{_ws}/login?next={quote(current_app_url(), safe='')}", type="primary")
    else:
        st.info("Zaloguj się, aby korzystać z aplikacji.")
        st.link_button("Zaloguj się", f"{_ws}/login?next={quote(current_app_url(), safe='')}", type="primary")
    st.stop()
st.session_state["account"] = _user          # None w trybie otwartym (brak kont i APP_PASSWORD)

# Symulator w React (port 8502, /symulator) jest teraz podstawowy: Streamlit pokazuje tylko tablicę z przejściem do niego. Stary Symulator zostaje na czas wdrożenia
# nowego (adres z ``?stary=1``) - wkrótce zostanie usunięty, więc nie dopisujemy tu nowych funkcji.
if os.environ.get("LTL_STREAMLIT_LANDING", "1") != "0" and st.query_params.get("stary") != "1":
    st.title("🚛 Symulator Tras LTL")
    _new = f"{workspace_url()}/symulator"
    st.success("**Symulator działa teraz w nowej wersji.** Ma wszystkie funkcje dotychczasowego (te same obliczenia i wyniki) oraz szybszą edycję tabel, "
               "zapis poprawek w jednej bazie zleceń (także w historii ofert i w trasach Kalkulatora) i paski postępu.")
    st.link_button("Otwórz nowy Symulator", _new, type="primary")
    st.caption("Dotychczasowy Symulator (Streamlit) jest jeszcze dostępny, ale zostanie wkrótce usunięty - nie rozwijamy go, a poprawki zleceń zrobione w nim "
               "nie trafiają do jednej bazy zleceń.")
    st.link_button("Użyj starego Symulatora (tymczasowo)", "?stary=1")
    st.stop()

# jedna strona (Symulator); Kalkulator to osobna aplikacja (React, port 8502), do której prowadzi link w nagłówku
page = st.navigation([st.Page("calculator.py", title="Symulator", icon="🚛", url_path="symulator", default=True)], position="hidden")
page.run()
