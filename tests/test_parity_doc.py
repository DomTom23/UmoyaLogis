"""Dokument parytetu (PARYTET_SYMULATORA.md) ma się nie rozjechać z kodem: każda funkcja ma status, każdy wskazany test istnieje, a liczba przypadków
porównania Streamlit <-> React zgadza się z tym, co obiecuje dokument."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "PARYTET_SYMULATORA.md").read_text(encoding="utf-8")
STATUSES = {"zgodne", "zgodne inaczej", "świadoma różnica", "odłożone"}


def _rows():
    for line in DOC.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and re.fullmatch(r"[A-F]\d+", cells[0]):
            yield cells


def test_every_feature_has_a_status_and_every_referenced_test_exists():
    rows = list(_rows())
    assert len(rows) >= 50, len(rows)
    ids = [r[0] for r in rows]
    assert len(ids) == len(set(ids)), "powtórzony identyfikator funkcji"
    for fid, feature, react, status, proof in rows:
        status = status.replace("*", "").strip()
        assert status in STATUSES, (fid, status)
        refs = re.findall(r"`(tests/[\w/]+\.py)(?:::(\w+))?`", proof)
        if status != "odłożone":
            assert refs, f"{fid}: brak dowodu (testu)"
        for path, name in refs:
            f = ROOT / path
            assert f.exists(), f"{fid}: brak pliku {path}"
            if name:
                assert re.search(rf"^def {name}\(", f.read_text(encoding="utf-8"), re.M), f"{fid}: brak testu {path}::{name}"


def test_document_states_the_real_number_of_comparison_cases():
    spec = importlib.util.spec_from_file_location("parity_cases", ROOT / "tests" / "test_parity_streamlit_react.py")
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    spec.loader.exec_module(mod)
    n = len(mod.CASES) + len(mod.FEATURE_CASES)
    assert f"**{n} przypadki**" in DOC, f"dokument mówi o innej liczbie przypadków niż jest ({n})"
