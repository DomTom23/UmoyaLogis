"""Uruchamia PRAWDZIWY Symulator w Streamlicie bez przeglądarki (``streamlit.testing.AppTest``) na podanym tekście ofert i zapisuje to, co użytkownik widzi:
tabelę kwalifikacji zleceń i rankingi wariantów LTL oraz FTL. Używa go ``tests/test_parity_streamlit_react.py`` (osobny proces: Streamlit trzyma stan w pamięci procesu).
Użycie: ``python tests/parity_runner.py BAZA.db TEKST.txt WYNIK.json [EXTRAS.json]`` (EXTRAS: ``wp`` punkty dodatkowe, ``owned`` zlecenia posiadane, ``fixed``, ``manual``)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def main(db: str, text_file: str, out_file: str, extras_file: str = "") -> None:
    os.environ.update(LTL_DB_PATH=db, LTL_GEOCACHE_PATH=str(Path(db).with_name("geo.json")))
    os.environ.pop("APP_PASSWORD", None)
    os.environ["LTL_STREAMLIT_LANDING"] = "0"                                # parytet dotyczy samego starego Symulatora, bez tablicy z przejściem do nowego
    import ltl.resources as resources
    from parity_geo import DeterministicGeo
    resources.Geocoder = DeterministicGeo                                   # geokoder bez internetu, taki sam jak po stronie React
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=900)
    extras = json.loads(Path(extras_file).read_text(encoding="utf-8")) if extras_file else {}
    from ltl.ownpoints import OWNED_ORDER_COLS, POINT_COLS, editor_frame
    if extras.get("wp"):
        at.session_state["wp_base"] = editor_frame(POINT_COLS, extras["wp"])                 # te same tabele, które użytkownik wypełnia w kroku „Start i punkty”
    if extras.get("owned"):
        at.session_state["owned_base"] = editor_frame(OWNED_ORDER_COLS, extras["owned"])
    if extras.get("fixed"):
        at.session_state["fixed_pending"] = set(extras["fixed"])
        at.session_state["fixed_applied"] = frozenset(extras["fixed"])                       # po „Ponów obliczenia”
    if extras.get("manual"):
        at.session_state["manual_variants"] = extras["manual"]
    at.run()
    at.checkbox(key="opt_online").set_value(False)
    at.text_area(key="raw_text").set_value(Path(text_file).read_text(encoding="utf-8"))
    next(b for b in at.button if b.label.startswith("🔍 Szukaj")).click()
    at.run()
    errors = [e.value for e in at.exception]
    frames = [d.value for d in at.dataframe]
    details = next((f for f in frames if hasattr(f, "columns") and "price_used_eur" in f.columns), None)
    def ranking_in(prefix: str):
        """Tabela rankingu z zakładki o danym początku nazwy (zakładka bez wariantów nie ma tabeli)."""
        for t in at.tabs:
            if t.label.startswith(prefix):
                for d in t.dataframe:
                    if hasattr(d.value, "columns") and "Zysk (EUR)" in d.value.columns and "Zlecenia" in d.value.columns:
                        return d.value
        return None
    rankings = {"ltl": ranking_in("🏆"), "ftl": ranking_in("🚚")}
    def rows(df):
        return json.loads(df.astype(object).where(df.notna(), None).to_json(orient="records", force_ascii=False)) if df is not None else None
    Path(out_file).write_text(json.dumps({
        "exceptions": errors, "details": rows(details), "rankings": {k: rows(v) for k, v in rankings.items()},
        "warnings": [w.value for w in at.warning], "errors": [e.value for e in at.error]}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:5])
