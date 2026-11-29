"""Zachowanie wpisanych danych strony (Kalkulatora lub Workspace) po przejściu na drugą stronę i powrocie.

Streamlit usuwa stan kontrolek, których aktualna strona nie rysuje (jeszcze przed uruchomieniem skryptu). Dlatego po każdym
przebiegu strony zapisujemy wartości jej kontrolek wejściowych w zwykłym kluczu sesji, a przy powrocie przywracamy je.
Nie dotyczy to przycisków, tabel edycji i wgrywania plików (ich wartości nie da się ustawiać), więc klucze kontrolek
wejściowych wyszukujemy w kodzie strony (analiza AST), zamiast zgadywać."""
from __future__ import annotations

import ast
import copy
from functools import lru_cache
from pathlib import Path

INPUT_WIDGETS = {"text_input", "text_area", "checkbox", "selectbox", "multiselect", "number_input", "radio", "slider",
                 "segmented_control", "toggle", "date_input", "time_input", "pills", "select_slider", "color_picker", "tabs"}
EXTRA_KEYS = ("stage",)             # zakładki etapów (klucz podany jako stała ltl.ui.STAGE_KEY)


@lru_cache(maxsize=4)
def input_keys(path: str) -> tuple[frozenset, tuple]:
    """(klucze stałe, prefiksy kluczy z f-stringów) kontrolek wejściowych w pliku strony."""
    exact, prefixes = set(EXTRA_KEYS), set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in INPUT_WIDGETS:
            key = next((k.value for k in node.keywords if k.arg == "key"), None)
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                exact.add(key.value)
            elif isinstance(key, ast.JoinedStr) and key.values and isinstance(key.values[0], ast.Constant):
                prefixes.add(str(key.values[0].value))
    return frozenset(exact), tuple(sorted(prefixes))


SHADOW, LAST_PAGE = "_shadow_inputs", "_last_page"
_ROOT = Path(__file__).resolve().parent.parent
PAGE_FILES = {"Kalkulator": [str(_ROOT / "calculator.py")],
              "Workspace": [str(_ROOT / "workspace_page.py"), str(_ROOT / "ltl" / "workspace_ui.py")]}


def _matching(state, path: str) -> list:
    exact, prefixes = input_keys(path)
    return [k for k in list(state.keys()) if k in exact or (prefixes and str(k).startswith(prefixes))]


def save_inputs(state, page: str, paths: list[str]) -> int:
    """Zapamiętuje (zwykłym kluczem sesji) wartości kontrolek wejściowych strony ``page``. Wołać po każdym przebiegu tej strony:
    przy zmianie strony Streamlit usuwa stan jej kontrolek jeszcze przed uruchomieniem skryptu, więc potem byłoby za późno."""
    saved = {}
    for path in paths:
        for k in _matching(state, path):
            try:
                saved[k] = copy.deepcopy(state[k])
            except Exception:
                pass
    state.setdefault(SHADOW, {})[page] = saved
    return len(saved)


def remember(state, page: str) -> int:
    """Zapisuje kontrolki strony ``page`` (pliki wg PAGE_FILES). Wołać na końcu skryptu strony i tuż przed ``st.stop()``
    (po ``st.stop()`` Streamlit nie pozwala już dotykać stanu sesji)."""
    return save_inputs(state, page, PAGE_FILES[page])


def restore_inputs(state, page: str) -> int:
    """Przy wejściu na stronę ``page`` z innej strony przywraca zapamiętane wartości jej kontrolek (tylko brakujące klucze)."""
    n = 0
    if state.get(LAST_PAGE) != page:
        for k, v in state.get(SHADOW, {}).get(page, {}).items():
            if k not in state:
                state[k] = v
                n += 1
    state[LAST_PAGE] = page
    return n
