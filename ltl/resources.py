"""Zasoby wspólne dla stron aplikacji (Kalkulator i Workspace): baza, geokoder i pamięć podręczna tras.

``st.cache_resource`` daje jedną instancję na proces, więc obie strony korzystają z tych samych obiektów."""
from __future__ import annotations

import streamlit as st

from .geo import Geocoder
from .routing import LRUCache
from .storage import Store


@st.cache_resource
def geocoder(online: bool) -> Geocoder:
    return Geocoder(online=online)


@st.cache_resource
def route_store() -> LRUCache:
    """Pamięć podręczna tras (zapisywane są trasy, w których choć część odcinków pochodzi z routingu); ograniczona."""
    return LRUCache(600)


@st.cache_resource
def store() -> Store:
    return Store()
