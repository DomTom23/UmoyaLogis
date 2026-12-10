"""Symulator: wysyłanie wybranego wariantu do Kalkulatora (jako nowa trasa auta albo nowy wariant istniejącej trasy).

Kalkulator to osobna aplikacja (React, port 8502); tu tylko zapisujemy dane do wspólnej bazy i linkujemy do niej."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import workspace as ws
from .storage import Store
from .ui import workspace_url

MODES = {"👤 Praca osobista": "personal", "👥 Praca grupowa": "group"}


def _identity() -> tuple[str, str]:
    """(nazwa do podpisu i dyspozytora, klucz właściciela planów osobistych). Z kontem: nazwa i login; bez kont - puste
    (praca osobista wymaga konta albo imienia wpisanego w Kalkulatorze)."""
    acct = st.session_state.get("account")
    return (acct["display_name"], acct["username"].casefold()) if acct else ("", "")


def _vehicle_label(v, overview: dict) -> str:
    info = overview.get(v.id)
    return v.name if not info else f"{v.name} · tras: {info['n_routes']} · zlec.: {info['n_orders']}"


def send_variant_ui(store: Store, variant, orders: pd.DataFrame, key: str, start_at=None) -> None:
    vehicles = store.vehicles()
    if vehicles.empty:
        st.caption("Aby wysłać wariant do Kalkulatora, dodaj najpierw pojazdy w Kalkulatorze (przycisk „Pojazdy”).")
        st.link_button("🧰 Otwórz Kalkulator", workspace_url())
        return
    user, owner_key = _identity()
    modes = {k: v for k, v in MODES.items() if v == "group" or user}
    c1, c2 = st.columns([2, 3])
    label = c1.radio("Gdzie zapisać", list(modes), key=f"send_mode_{key}", horizontal=True,
                     help="Praca osobista wymaga konta (zaloguj się)." if not user else None)
    scope = modes[label]
    owner = owner_key if scope == "personal" else ""
    overview = store.routes_overview(scope, owner)
    ids = list(vehicles["id"])
    names = {v.id: _vehicle_label(v, overview) for v in vehicles.itertuples()}
    vid = c2.selectbox("Auto", ids, key=f"send_vehicle_{key}", format_func=names.get)
    routes = store.list_routes(scope, owner, vid, status="draft")                 # nowy wariant można dodać tylko do trasy roboczej
    target = {0: "➕ Nowa trasa"}
    for r in routes:
        target[r["id"]] = f"Nowy wariant w trasie {r['code']}"
    choice = st.selectbox("Dodaj jako", list(target), key=f"send_target_{key}_{scope}_{vid}", format_func=target.get)
    done_key = f"send_done_{key}"

    def do_send():
        plan = ws.from_variant(variant, orders, ws.new_plan(f"Wariant {' + '.join(variant.order_ids)}"), start_at=start_at)
        for o in plan["orders"]:
            o["dispatcher"] = o["dispatcher"] or user
            o["pool_fmt"] = st.session_state.get("fmt_active", "")             # lista zleceń, z której pochodzi (edycje w Kalkulatorze wrócą na nią)
        try:
            if choice == 0:
                store.create_route(scope, owner, vid, plan, by=user or "—")
            else:
                store.add_variant(choice, plan, label="", by=user or "—")
        except Exception:                                     # trasa mogła zostać usunięta przez kogoś innego
            st.session_state[done_key] = ("warning", "Nie udało się zapisać (trasa mogła zostać zmieniona) - spróbuj ponownie.")
            return
        st.session_state[done_key] = ("success", f"Wysłano wariant do auta {names[vid].split(' · ')[0]}.")

    start = ws.start_of_variant(variant)
    if start:                                                 # ten sam punkt początkowy (i ręczna data wyjazdu) trafia do trasy w Kalkulatorze
        when = f", wyjazd {start_at:%d.%m.%Y %H:%M}" if start_at else ""
        st.caption(f"Punkt początkowy z Symulatora ({start['country']} {start['postal']} {start['city']}".rstrip() + f"{when}) zostanie startem trasy w Kalkulatorze.")
    st.button("🧰 Wyślij do Kalkulatora", key=f"send_btn_{key}", on_click=do_send, type="primary")
    if done_key in st.session_state:
        level, msg = st.session_state[done_key]
        getattr(st, level)(msg)
        if level == "success":
            st.link_button("🧰 Otwórz Kalkulator", workspace_url())
