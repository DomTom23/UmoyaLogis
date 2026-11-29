"""Symulator Tras LTL - aplikacja Streamlit.  Uruchomienie: streamlit run app.py

Dwie osobne strony (karty): „Kalkulator” (calculator.py - wyszukiwanie doładunków) i „Workspace” (workspace_page.py -
auta, trasy, warianty). Każda ma własny adres (/kalkulator, /workspace), więc Workspace można otworzyć w osobnej karcie
przeglądarki; strona Workspace nie uruchamia obliczeń Kalkulatora."""
from __future__ import annotations

import os

import streamlit as st

from ltl.auth import password_ok
from ltl.keepstate import restore_inputs
from ltl.ui import inject_css

st.set_page_config(page_title="Symulator Tras LTL", page_icon="🚛", layout="wide")
inject_css()

# opcjonalne wspólne hasło (serwer biurowy): ustaw APP_PASSWORD w pliku .env
_APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
if _APP_PASSWORD and not st.session_state.get("authed"):
    st.title("🚛 Symulator Tras LTL")
    with st.form("login_form"):
        entered = st.text_input("Hasło", type="password")
        if st.form_submit_button("Zaloguj", type="primary"):
            if password_ok(entered, _APP_PASSWORD):
                st.session_state.authed = True
                st.rerun()
            st.error("Nieprawidłowe hasło.")
    st.stop()

page = st.navigation([
    st.Page("calculator.py", title="Kalkulator", icon="🧮", url_path="kalkulator", default=True),
    st.Page("workspace_page.py", title="Workspace", icon="🧰", url_path="workspace"),
], position="top")

# Streamlit usuwa stan kontrolek, których aktualna strona nie rysuje (jeszcze przed uruchomieniem skryptu) - bez tego dane
# wpisane w Kalkulatorze (oferty, filtry, wybrany format ustawień) znikałyby po wejściu do Workspace i powrocie.
# Każda strona zapamiętuje swoje kontrolki na końcu przebiegu (ltl.keepstate.remember), tu je przywracamy przy wejściu.
restore_inputs(st.session_state, page.title)
page.run()
