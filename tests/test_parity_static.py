"""Parytet Symulatora (statyczny): każde pole ustawień ze starego Symulatora (Streamlit, ``calculator.py``) istnieje w schemacie ustawień React (``settings_ui``),
a zakresy liczb są te same. Plik Streamlita czytamy jak tekst (AST) - bez uruchamiania go."""
import ast
from pathlib import Path

from ltl import settings

SRC = Path(__file__).resolve().parent.parent / "calculator.py"


def _schema_keys() -> set[str]:
    out: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("key"), str):
                out.add(x["key"])
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(settings.settings_ui())
    return out


def _streamlit_widgets():
    """Pola ustawień ze starego Symulatora: ``(klucz, rodzaj widgetu, dolna granica, górna granica)``."""
    out = []
    for n in ast.walk(ast.parse(SRC.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("number_input", "slider", "checkbox", "selectbox", "radio", "multiselect", "text_input"):
            kw = {x.arg: x.value for x in n.keywords}
            key = kw.get("key")
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value.startswith("s_"):
                args = [a.value if isinstance(a, ast.Constant) else None for a in n.args]
                lo, hi = (args[1], args[2]) if n.func.attr in ("number_input", "slider") and len(args) >= 3 else (None, None)
                out.append((key.value, n.func.attr, lo, hi))
    return out


def test_every_streamlit_setting_exists_in_the_react_schema_with_the_same_range():
    widgets = _streamlit_widgets()
    assert len(widgets) >= 55, len(widgets)                                      # pilnuje, że parser w ogóle coś znalazł
    missing = sorted({k for k, *_ in widgets} - _schema_keys())
    assert not missing, f"Ustawienia Streamlita bez odpowiednika w React: {missing}"
    bad = []
    for key, kind, lo, hi in widgets:
        if kind in ("number_input", "slider") and lo is not None and hi is not None:
            spec = settings.SPEC[key]
            if (float(spec[2]), float(spec[3])) != (float(lo), float(hi)):
                bad.append((key, (lo, hi), (spec[2], spec[3])))
    assert not bad, f"Różne zakresy (Streamlit vs schemat): {bad}"
