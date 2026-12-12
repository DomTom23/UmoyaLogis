"""Raport duplikatów na zestawie ofert (np. eksport „Historia ofert” z aplikacji): porównuje dawne i nowe wykrywanie duplikatów.

Użycie:
    python scripts/dup_report.py historia_ofert.csv                 # kody + miejscowości + okna dat (bez współrzędnych)
    python scripts/dup_report.py historia_ofert.csv --geo           # + położenie na mapie i zapora w wariancie (Geocoder: lokalna baza kodów / internet)
    python scripts/dup_report.py historia_ofert.csv --geo --offline # współrzędne tylko z lokalnej bazy i pamięci podręcznej (bez internetu)
Wyniki: podsumowanie w konsoli oraz pliki ``dup_report_groups.csv`` (co uznano za duplikat czego i dlaczego warto sprawdzić)
i ``dup_report_survivors.csv`` (pary, które przeszły przez filtr, a wyglądają na ten sam ładunek) w katalogu ``--out``.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ltl.duplicates import DupParams, city_key, prefix  # noqa: E402
from ltl.eligibility import FleetProfile  # noqa: E402
from ltl.pipeline import classify_orders, geo_duplicates, mark_duplicates  # noqa: E402
from ltl.pricing import DEFAULT_RULES  # noqa: E402

try:                                                      # gałąź z osobną obsługą FTL
    from ltl.eligibility import is_ftl
except ImportError:                                        # starsza gałąź: FTL = typ z oferty albo > 11,9 LDM
    def is_ftl(df):
        return (df["load_type"].astype(str).str.upper() == "FTL") | (pd.to_numeric(df["ldm"], errors="coerce") > 11.9)

LEGACY = dict(chain=False, city_match=False, date_windows=False)       # dawne zasady (3 km, daty równe, parami)


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig", dtype={"start_postal": str, "end_postal": str})
    if "id" not in df.columns:
        raise SystemExit("Plik musi mieć kolumny jak eksport „Historia ofert” (id, start_country, start_postal, ..., weight_t, ldm).")
    df["id"] = "H" + df["id"].astype(str)
    for c in ("load_date", "unload_date"):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce").dt.date
    for c in ("vehicles", "body", "extras", "description", "load_type", "client", "start_city", "end_city", "source"):
        df[c] = df[c].fillna("") if c in df.columns else ""
    return df


def classify(df: pd.DataFrame, prm: DupParams, geo: bool, offline: bool):
    from ltl.geo import Geocoder, add_coordinates
    orders = classify_orders(df.copy(), DEFAULT_RULES, True, FleetProfile(), prm)
    if geo:
        use = orders["exclusion"] == ""
        g = Geocoder(online=not offline)
        located = add_coordinates(orders[use], g)
        for col in ("start_lat", "start_lon", "end_lat", "end_lon", "start_geo", "end_geo", "geo_precise"):
            orders[col] = located[col].reindex(orders.index)
        prio = (orders["exclusion"] == "").astype(float) * 1e9 + orders["price_used_eur"].fillna(0.0)
        orders = mark_duplicates(orders, geo_duplicates(orders[use], prio[use], prm))
    return orders


def rel(a, b) -> float:
    a, b = float(a), float(b)
    return abs(a - b) / max(a, b, 1e-9)


def audit(o: pd.DataFrame, ids) -> pd.DataFrame:
    by = o.set_index("id")
    rows = []
    for i in ids:
        rep = re.search(r"duplikat (\S+)", by.loc[i, "exclusion"]).group(1)
        a, b = by.loc[i], by.loc[rep]
        rows.append({"id": i, "wzorzec": rep, "start": f"{a.start_country} {a.start_postal} {a.start_city}", "cel": f"{a.end_country} {a.end_postal} {a.end_city}",
                     "wzorzec_start": f"{b.start_country} {b.start_postal} {b.start_city}", "wzorzec_cel": f"{b.end_country} {b.end_postal} {b.end_city}",
                     "data": a.load_date, "wzorzec_data": b.load_date, "waga": a.weight_t, "wzorzec_waga": b.weight_t, "ldm": a.ldm, "wzorzec_ldm": b.ldm,
                     "cena": a.price_eur, "wzorzec_cena": b.price_eur, "klient": a.client, "wzorzec_klient": b.client,
                     "waga_ldm_zbliżone": rel(a.weight_t, b.weight_t) <= 0.10 and rel(a.ldm, b.ldm) <= 0.10})
    return pd.DataFrame(rows)


def survivors(o: pd.DataFrame, geo: bool, radius: float = 35.0) -> pd.DataFrame:
    """Pary ofert, które przeszły filtr, a wyglądają na ten sam ładunek: ta sama data i (te same miejscowości LUB te same 3 znaki kodów
    LUB - przy ``geo`` - oba końce w promieniu ``radius`` km) oraz zbliżone (+-10%) waga i LDM."""
    from ltl.geo import haversine_km
    k = o[o.exclusion == ""].copy()
    k["sp"] = [prefix(c, p, 3) for c, p in zip(k.start_country, k.start_postal)]
    k["ep"] = [prefix(c, p, 3) for c, p in zip(k.end_country, k.end_postal)]
    k["sc"], k["ec"] = k.start_city.map(city_key), k.end_city.map(city_key)
    out = []
    for _, g in k.groupby(["start_country", "end_country", "load_date"], dropna=False):
        r = g.to_dict("records")
        for i in range(len(r)):
            for j in range(i + 1, len(r)):
                a, b = r[i], r[j]
                if rel(a["weight_t"], b["weight_t"]) > 0.10 or rel(a["ldm"], b["ldm"]) > 0.10:
                    continue
                why = []
                if a["sc"] and a["sc"] == b["sc"] and a["ec"] and a["ec"] == b["ec"]:
                    why.append("te same miejscowości")
                if a["sp"] == b["sp"] and a["ep"] == b["ep"]:
                    why.append("te same początki kodów")
                precise = all(str(r.get(x)) not in ("kraj", "prefiks") for r in (a, b) for x in ("start_geo", "end_geo"))
                if geo and precise and all(pd.notna(a.get(x)) and pd.notna(b.get(x)) for x in ("start_lat", "end_lat")):
                    if haversine_km(a["start_lat"], a["start_lon"], b["start_lat"], b["start_lon"]) <= radius and \
                            haversine_km(a["end_lat"], a["end_lon"], b["end_lat"], b["end_lon"]) <= radius:
                        why.append(f"końce w promieniu {radius:g} km")
                if why:
                    out.append({"id_a": a["id"], "id_b": b["id"], "powód": "; ".join(why), "trasa": f'{a["start_country"]} {a["start_city"]} -> {a["end_country"]} {a["end_city"]}',
                                "data": a["load_date"], "waga_a": a["weight_t"], "waga_b": b["weight_t"], "ldm_a": a["ldm"], "ldm_b": b["ldm"]})
    return pd.DataFrame(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--geo", action="store_true", help="ustal współrzędne (Geocoder) i sprawdź duplikaty na mapie oraz zaporę")
    ap.add_argument("--offline", action="store_true", help="przy --geo: bez internetu (lokalna baza kodów i pamięć podręczna)")
    ap.add_argument("--out", type=Path, default=Path("."))
    a = ap.parse_args(argv)
    df = load(a.csv)
    legacy = DupParams(geo_radius_km=3.0, **LEGACY)
    new = DupParams()
    base = classify(df, DupParams(enabled=False), False, True)
    old, nw = classify(df, legacy, a.geo, a.offline), classify(df, new, a.geo, a.offline)
    dups = lambda o: [i for i, e in zip(o.id, o.exclusion) if "duplikat" in e]
    d_old, d_new = dups(old), dups(nw)
    extra = [i for i in d_new if i not in set(d_old)]
    elig = lambda o: int((o.exclusion == "").sum())
    print(f"Ofert: {len(df)} | kwalifikujących się bez filtra duplikatów: {elig(base)} (FTL w zestawie: {int(is_ftl(df).sum())})")
    print(f"Duplikaty STARE: {len(d_old)} -> kwalifikujących się {elig(old)} | NOWE: {len(d_new)} -> {elig(nw)} (dodatkowo wykryte: {len(extra)})")
    if a.geo:
        placed = nw["start_geo"].astype(str).value_counts().to_dict() if "start_geo" in nw.columns else {}
        print("Źródła położenia załadunków:", placed, "(kraj/prefiks = nie ustalono dokładnie, takie oferty pomija warstwa mapowa)")
        if placed.get("kraj", 0) + placed.get("prefiks", 0) > 0.5 * max(sum(placed.values()), 1):
            print("UWAGA: większości kodów nie udało się zlokalizować - warstwa mapowa i zapora nic nie sprawdzą. Zbuduj lokalną bazę kodów "
                  "(scripts/build_postal_db.py) albo uruchom z dostępem do internetu (bez --offline).")
    groups = audit(nw, d_new)
    sizes = Counter(groups["wzorzec"])
    print("Grupy duplikatów (liczba duplikatów na wzorzec):", dict(sorted(Counter(sizes.values()).items())), "| największe:", sizes.most_common(3))
    if len(groups):
        print(f"Duplikaty ze zbliżoną wagą i LDM (+-10%) względem wzorca: {groups['waga_ldm_zbliżone'].mean():.0%} - reszta to ta sama trasa z inną wagą/LDM "
              "(zgodnie z zasadą „te same punkty = ten sam ładunek”; warto przejrzeć przykłady)")
    for name, o in (("STARE", old), ("NOWE", nw)):
        s = survivors(o, a.geo)
        print(f"Pary, które przeszły filtr, a wyglądają na ten sam ładunek ({name}): {len(s)}")
        if name == "NOWE":
            s.to_csv(a.out / "dup_report_survivors.csv", sep=";", index=False, encoding="utf-8-sig")
    groups.to_csv(a.out / "dup_report_groups.csv", sep=";", index=False, encoding="utf-8-sig")
    print(f"Zapisano: {a.out / 'dup_report_groups.csv'}, {a.out / 'dup_report_survivors.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
