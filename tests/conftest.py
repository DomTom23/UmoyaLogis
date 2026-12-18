"""Ustawienia wspólne dla wszystkich testów."""
import os

import pytest

os.environ.setdefault("LTL_NBP", "0")                 # testy nie odpytują NBP (wątek aktualizacji kursów wyłączony; ltl/nbp.py sprawdza się z atrapą pobierania)


@pytest.fixture(autouse=True)
def _old_streamlit_simulator_without_the_landing_page(monkeypatch):
    """Testy dotyczące Streamlita sprawdzają stary Symulator, więc bez tablicy z przejściem do nowego (``app.py`` pokazuje ją, gdy nie ma ``?stary=1``)."""
    monkeypatch.setenv("LTL_STREAMLIT_LANDING", "0")
