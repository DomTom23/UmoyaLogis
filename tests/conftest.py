"""Ustawienia wspólne dla wszystkich testów."""
import os

import pytest

os.environ.setdefault("LTL_NBP", "0")                 # testy nie odpytują NBP (wątek aktualizacji kursów wyłączony; ltl/nbp.py sprawdza się z atrapą pobierania)
