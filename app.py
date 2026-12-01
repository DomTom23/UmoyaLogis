"""Symulator Tras LTL - aplikacja Streamlit.  Uruchomienie: streamlit run app.py

Dwie osobne strony (karty): „Kalkulator” (calculator.py - wyszukiwanie doładunków) i „Workspace” (workspace_page.py -
auta, trasy, warianty). Każda ma własny adres (/kalkulator, /workspace), więc Workspace można otworzyć w osobnej karcie
przeglądarki; strona Workspace nie uruchamia obliczeń Kalkulatora."""
from __future__ import annotations

from urllib.parse import quote

import streamlit as st

from ltl import resources
from ltl.accounts import COOKIE, Accounts
from ltl.keepstate import restore_inputs
from ltl.ui import current_app_url, inject_css, workspace_url

st.set_page_config(page_title="Symulator Tras LTL", page_icon="🚛", layout="wide")
inject_css()

# logowanie: konta użytkowników (wspólne z Workspace - ciasteczko sesji obejmuje oba porty tego samego serwera)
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

page = st.navigation([
    st.Page("calculator.py", title="Kalkulator", icon="🧮", url_path="kalkulator", default=True),
    st.Page("workspace_page.py", title="Workspace", icon="🧰", url_path="workspace"),
], position="top")

# Streamlit usuwa stan kontrolek, których aktualna strona nie rysuje (jeszcze przed uruchomieniem skryptu) - bez tego dane
# wpisane w Kalkulatorze (oferty, filtry, wybrany format ustawień) znikałyby po wejściu do Workspace i powrocie.
# Każda strona zapamiętuje swoje kontrolki na końcu przebiegu (ltl.keepstate.remember), tu je przywracamy przy wejściu.
restore_inputs(st.session_state, page.title)
page.run()
