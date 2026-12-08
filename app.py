"""Symulator Tras LTL - aplikacja Streamlit.  Uruchomienie: streamlit run app.py

To jest Symulator (calculator.py - wyszukiwanie doładunków). Kalkulator (auta, trasy, warianty) to osobna aplikacja
w React z API (api/app.py, katalog web/), uruchamiana na porcie 8502; logowanie kontami jest wspólne."""
from __future__ import annotations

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

# jedna strona (Symulator); Kalkulator to osobna aplikacja (React, port 8502), do której prowadzi link w nagłówku
page = st.navigation([st.Page("calculator.py", title="Symulator", icon="🚛", url_path="symulator", default=True)], position="hidden")
page.run()
