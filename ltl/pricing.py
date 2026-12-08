"""Ceny szacunkowe dla zleceń bez ceny.

Zlecenie bez ceny dostaje cenę sztuczną = stawka (EUR/LDM) × LDM, wg reguły dla kraju załadunku lub rozładunku.
Do wariantów trafia tylko wtedy, gdy ta cena osiąga minimalny przychód reguły; inaczej (albo gdy żadna reguła
nie pasuje) zostaje wyłączone, jak „Do negocjacji”. Dotyczy tylko tras międzynarodowych. Gdy pasuje kilka reguł, obowiązuje ta o najwyższej stawce.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .eligibility import is_ftl

FROM, TO, BOTH = "from", "to", "both"


@dataclass(frozen=True)
class PriceRule:
    label: str
    direction: str            # "from" = załadunek w kraju, "to" = rozładunek w kraju, "both" = jedno z dwóch
    country: str              # kod ISO, np. "CH"; kilka krajów po przecinku: "BE,NL,LU,DE"
    eur_per_ldm: float
    min_revenue_eur: float
    enabled: bool = True
    exceptions: str = ""      # trasy, których reguła NIE dotyczy: "GB>FR,CH>FR" (kraj załadunku > kraj rozładunku)

    @property
    def countries(self) -> tuple[str, ...]:
        return tuple(c.strip().upper() for c in self.country.split(",") if c.strip())

    @property
    def excluded_pairs(self) -> frozenset[tuple[str, str]]:
        return frozenset(parse_pairs(self.exceptions))

    def excludes(self, start: str, end: str) -> bool:
        """Czy trasa start -> end jest wyłączona z reguły (``*`` zamiast kraju = każdy kraj)."""
        p = self.excluded_pairs
        return (start, end) in p or (start, "*") in p or ("*", end) in p


def parse_pairs(text) -> list[tuple[str, str]]:
    """„GB>FR, CH>*" -> [("GB", "FR"), ("CH", "*")]; niepoprawne wpisy (nie dwa dwuliterowe kody ani ``*``) są pomijane."""
    out = []
    for tok in str(text or "").replace(";", ",").split(","):
        a, sep, b = tok.replace(" ", "").upper().partition(">")
        if sep and all(len(x) == 2 and x.isalpha() or x == "*" for x in (a, b)) and (a, b) != ("*", "*"):
            out.append((a, b))
    return out


# Z GB i CH obowiązują stawki z Anglii / ze Szwajcarii (150) do całej Europy: reguły „do ...” i „Europa” nie dotyczą tras z GB / CH
EUROPE_EXCEPTIONS = "GB>*,CH>*"
EUROPE_EXCEPTIONS_OLD = ("GB>FR,CH>FR", ",".join(f"{o}>{d}" for o in ("GB", "CH") for d in ("FR", "IT", "AT", "CZ", "SK")))   # poprzednie wersje

DEFAULT_RULES = (
    PriceRule("z Szwajcarii", FROM, "CH", 150.0, 500.0),
    PriceRule("do Szwajcarii", TO, "CH", 250.0, 500.0, True, "GB>*"),
    PriceRule("do Anglii", TO, "GB", 300.0, 500.0, True, "CH>*"),
    PriceRule("z Anglii", FROM, "GB", 150.0, 500.0),
    # dawniej „z/do BENELUX i DE" (BE,NL,LU,DE)
    PriceRule("Europa", BOTH, "BE,NL,LU,DE,IT,AT,CZ,SK,FR", 200.0, 500.0, True, EUROPE_EXCEPTIONS),
)

# stara domyślna reguła BENELUX i DE zapisana w formatach ustawień -> „Europa" (Włochy, Austria, Czechy, Słowacja, Francja dodane)
LEGACY_EUROPE = ("z/do BENELUX i DE", {"BE", "NL", "LU", "DE"})


def migrate_rule_records(records: list) -> list:
    """Reguły zapisane w formacie (rekordy z edytora): nietknięta reguła „z/do BENELUX i DE" staje się regułą „Europa" z dodanymi
    krajami; stawka, minimum i włączenie zostają takie, jakie ustawił użytkownik. Własne zmiany kraju lub nazwy nie są ruszane."""
    europe = next(r for r in DEFAULT_RULES if r.label == "Europa")
    out = []
    for rec in records:
        codes = {c.strip().upper() for c in str(rec.get("Kraj") or "").replace(";", ",").replace(" ", ",").split(",") if c.strip()}
        if rec.get("Reguła") == LEGACY_EUROPE[0] and codes == LEGACY_EUROPE[1]:
            rec = {**rec, "Reguła": europe.label, "Kraj": europe.country, "Wyjątki (zał.>rozł.)": europe.exceptions}
        elif (rec.get("Reguła") == europe.label and codes == set(europe.countries)
              and str(rec.get("Wyjątki (zał.>rozł.)") or "").replace(" ", "") in EUROPE_EXCEPTIONS_OLD):
            rec = {**rec, "Wyjątki (zał.>rozł.)": europe.exceptions}                  # nietknięte wyjątki z poprzedniej wersji
        elif (rec.get("Reguła") in ("do Szwajcarii", "do Anglii") and not str(rec.get("Wyjątki (zał.>rozł.)") or "").strip()
              and codes == ({"CH"} if rec["Reguła"] == "do Szwajcarii" else {"GB"})):
            dflt = next(r for r in DEFAULT_RULES if r.label == rec["Reguła"])
            rec = {**rec, "Wyjątki (zał.>rozł.)": dflt.exceptions}                    # z GB/CH obowiązuje ich własna stawka
        out.append(rec)
    return out

RULE_COLUMNS = ["Aktywna", "Reguła", "Kierunek", "Kraj", "EUR/LDM", "Min. przychód (EUR)", "Wyjątki (zał.>rozł.)"]
DIRECTION_LABELS = {FROM: "z kraju (załadunek)", TO: "do kraju (rozładunek)", BOTH: "z lub do kraju"}


def rules_to_frame(rules) -> pd.DataFrame:
    return pd.DataFrame([[r.enabled, r.label, DIRECTION_LABELS[r.direction], r.country, r.eur_per_ldm,
                          r.min_revenue_eur, r.exceptions] for r in rules], columns=RULE_COLUMNS)


def frame_to_rules(df: pd.DataFrame) -> tuple[PriceRule, ...]:
    """Odwrotność rules_to_frame; niepoprawne wiersze (brak kraju, stawki) są pomijane."""
    rev = {v: k for k, v in DIRECTION_LABELS.items()}
    out = []
    for r in df.itertuples(index=False):
        codes = [c.strip().upper() for c in str(r[3] or "").replace(";", ",").replace(" ", ",").split(",") if c.strip()]
        country = ",".join(codes)
        direction = rev.get(r[2])
        if not codes or any(len(c) != 2 for c in codes) or direction is None or pd.isna(r[4]) or float(r[4]) <= 0:
            continue
        exc = ",".join(f"{a}>{b}" for a, b in parse_pairs(r[6] if len(r) > 6 and not pd.isna(r[6]) else ""))
        out.append(PriceRule(str(r[1] or f"{r[2]} {country}"), direction, country, float(r[4]),
                             0.0 if pd.isna(r[5]) else float(r[5]), bool(r[0]), exc))
    return tuple(out)


def _matching(row, rules) -> list[PriceRule]:
    if row["start_country"] == row["end_country"]:
        return []        # krajowe (np. GB -> GB) nie podpadają pod stawki "z/do kraju"
    return [r for r in rules if r.enabled and not r.excludes(row["start_country"], row["end_country"]) and (
        (r.direction in (FROM, BOTH) and row["start_country"] in r.countries)
        or (r.direction in (TO, BOTH) and row["end_country"] in r.countries))]


def apply_price_rules(orders: pd.DataFrame, rules, enabled: bool = True) -> pd.DataFrame:
    """Dodaje kolumny: price_used_eur (cena do optymalizacji), price_kind ('oferta' | 'szacunek' | 'brak'),
    price_note (opis reguły / powodu wykluczenia). Zlecenia FTL bez ceny nie dostają szacunku."""
    df = orders.copy()
    used, kind, note = [], [], []
    for (_, row), ftl in zip(df.iterrows(), is_ftl(df)):
        if pd.notna(row["price_eur"]):
            used.append(float(row["price_eur"])), kind.append("oferta"), note.append("")
            continue
        if ftl:                           # FTL (cały pojazd): ceny szacunkowe za LDM nie mają sensu - wyłączone
            used.append(float("nan")), kind.append("brak"), note.append("FTL: bez ceny szacunkowej")
            continue
        matches = _matching(row, rules) if enabled else []
        if not matches:
            used.append(float("nan")), kind.append("brak"), note.append("brak ceny i pasującej reguły")
            continue
        rule = max(matches, key=lambda r: r.eur_per_ldm)
        est = round(float(row["ldm"]) * rule.eur_per_ldm, 2)
        if est + 1e-9 >= rule.min_revenue_eur:
            used.append(est), kind.append("szacunek")
            note.append(f"{rule.label}: {row['ldm']:g} LDM × {rule.eur_per_ldm:g} EUR")
        else:
            used.append(float("nan")), kind.append("brak")
            note.append(f"{rule.label}: szacunek {est:.0f} EUR poniżej minimum {rule.min_revenue_eur:.0f} EUR")
    df["price_used_eur"], df["price_kind"], df["price_note"] = used, kind, note
    return df


def limit_estimates_by_cost(orders: pd.DataFrame, distance_km, cost, max_ratio: float = 2.0) -> pd.DataFrame:
    """Cena szacunkowa jest używana tylko wtedy, gdy przychód nie przekracza ``max_ratio`` kosztów zlecenia (czyli koszt
    stanowi co najmniej 1/max_ratio przychodu: dla 2,0 - minimum 50%). Koszt zlecenia = koszt przejazdu jego dystansu
    z dwoma przystankami (``costs.operating_cost``). Zbyt „zyskowny” szacunek jest odrzucany jak brak ceny; ceny z ofert
    zlecenia już wykluczone z innego powodu i zlecenia bez dystansu nie podlegają temu filtrowi. ``max_ratio`` <= 0 wyłącza filtr."""
    if max_ratio <= 0 or orders.empty:
        return orders
    from .costs import operating_cost
    df = orders.copy()
    price, kind, note, excl = (df[c].tolist() for c in ("price_used_eur", "price_kind", "price_note", "exclusion"))
    for i, (p, k, d) in enumerate(zip(price, kind, pd.Series(distance_km).reindex(df.index).tolist())):
        if k != "szacunek" or excl[i] or pd.isna(p) or pd.isna(d) or d <= 0:
            continue
        c = operating_cost(float(d), 2, cost)["total"]
        if p > max_ratio * c + 1e-9:
            why = f"szacunek {p:.0f} EUR to ponad {max_ratio:g} x koszt zlecenia ({c:.0f} EUR, {d:.0f} km)"
            price[i], kind[i], note[i] = float("nan"), "brak", why
            excl[i] = (f"{excl[i]}, " if excl[i] else "") + "bez ceny: " + why
    df["price_used_eur"], df["price_kind"], df["price_note"], df["exclusion"] = price, kind, note, excl
    return df
