"""Ceny szacunkowe dla zleceń bez ceny.

Zlecenie bez ceny dostaje cenę sztuczną = stawka (EUR/LDM) × LDM, wg reguły dla kraju załadunku lub rozładunku.
Do wariantów trafia tylko wtedy, gdy ta cena osiąga minimalny przychód reguły; inaczej (albo gdy żadna reguła
nie pasuje) zostaje wyłączone, jak „Do negocjacji”. Dotyczy tylko tras międzynarodowych. Gdy pasuje kilka reguł, obowiązuje ta o najwyższej stawce.

**Krótkie trasy** (``ShortRule``): ładunek LTL na trasie do ``max_km`` km ma osobne szacowanie - cena stała zależna od LDM (domyślnie
1-3,9 LDM = 300 EUR, 4-11,9 LDM = 500 EUR) zamiast stawki za LDM wg kraju; powyżej tej odległości obowiązują reguły krajów jak dotąd.
Każda cena szacunkowa ma opis (``price_note``: skąd się wzięła i jak policzona) i nazwę reguły (``price_rule``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from .eligibility import is_ftl

FROM, TO, BOTH = "from", "to", "both"


def _g(x: float) -> str:
    """Liczba po polsku bez zbędnych zer: 3.9 -> „3,9”, 300.0 -> „300”."""
    return f"{x:g}".replace(".", ",")


def _eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


@dataclass(frozen=True)
class ShortRule:
    """Osobne szacowanie ceny ładunków LTL na krótkich trasach (do ``max_km`` km włącznie): cena stała zależna od LDM.
    ``ldm_from`` <= LDM < ``ldm_split`` -> ``price_low``; ``ldm_split`` <= LDM <= ``ldm_to`` -> ``price_high``. Ładunek poza przedziałem
    (np. poniżej ``ldm_from``) nie podpada pod tę regułę i jest szacowany jak dotąd (stawki krajów)."""
    enabled: bool = True
    max_km: float = 300.0
    ldm_from: float = 1.0
    ldm_split: float = 4.0
    ldm_to: float = 11.9
    price_low: float = 300.0
    price_high: float = 500.0

    def tier(self, ldm: float) -> tuple[float, str] | None:
        """(cena, opis przedziału LDM) albo None, gdy LDM jest poza przedziałami tej reguły."""
        if pd.isna(ldm) or ldm < self.ldm_from - 1e-9 or ldm > self.ldm_to + 1e-9:
            return None
        if ldm < self.ldm_split - 1e-9:
            return self.price_low, f"{_g(self.ldm_from)}–{_g(round(self.ldm_split - 0.1, 1))} LDM"
        return self.price_high, f"{_g(self.ldm_split)}–{_g(self.ldm_to)} LDM"

    @property
    def label(self) -> str:
        return f"krótka trasa do {_g(self.max_km)} km"

    def applies(self, ldm: float, km: float | None) -> tuple[float, str] | None:
        """Cena i opis przedziału, gdy ładunek o ``ldm`` LDM na trasie ``km`` km podpada pod regułę; inaczej None."""
        if not self.enabled or km is None or pd.isna(km) or km <= 0 or km > self.max_km + 1e-9:
            return None
        return self.tier(ldm)

    def describe(self, ldm: float, km: float, tier_label: str, price: float, km_source: str) -> str:
        """Pełny opis szacunku: dlaczego ta cena (odległość i jej źródło, przedział LDM, limit trasy)."""
        where = f"trasa {_g(km)} km z oferty" if km_source == "oferta" else \
            f"trasa ok. {_g(km)} km (szacunek z położenia kodów pocztowych × 1,3, bo oferta nie podaje dystansu)"
        return (f"Szacunek wg reguły „{self.label}”: {where} (limit {_g(self.max_km)} km), {_g(float(ldm))} LDM (przedział {tier_label}) "
                f"→ stała cena {_eur(price)} EUR.")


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


def _offer_km(row) -> float | None:
    """Dystans podany w ofercie (None, gdy brak albo nie jest dodatni)."""
    d = row["distance_km"] if "distance_km" in row.index else None
    return float(d) if d is not None and pd.notna(d) and float(d) > 0 else None


def _low_offer(price, enabled: bool, min_offer_eur: float) -> bool:
    """Czy cena z oferty jest poniżej progu, od którego cenę z giełdy uznajemy za wiarygodną (wtedy wyceniamy szacunkiem jak ofertę bez ceny)."""
    return bool(enabled and min_offer_eur and min_offer_eur > 0 and pd.notna(price) and float(price) < min_offer_eur - 1e-9)


def _low_note(price, min_offer_eur: float) -> str:
    return f"Cena z oferty {_eur(float(price))} EUR jest poniżej progu {_eur(min_offer_eur)} EUR - użyto szacunku. "


def apply_price_rules(orders: pd.DataFrame, rules, enabled: bool = True, short: ShortRule | None = None,
                      min_offer_eur: float = 0.0) -> pd.DataFrame:
    """Dodaje kolumny: price_used_eur (cena do optymalizacji), price_kind ('oferta' | 'szacunek' | 'brak'),
    price_note (pełny opis: skąd cena albo dlaczego jej nie ma), price_rule (nazwa użytej reguły szacunku).
    Zlecenia FTL bez ceny nie dostają szacunku. ``short``: osobne szacowanie krótkich tras - działa tu tylko dla ofert z podanym
    dystansem (dla pozostałych odległość ustala dopiero ``pipeline.analyze_orders`` z położenia kodów: ``apply_short_rule_by_distance``).
    ``min_offer_eur`` > 0 (przy włączonych szacunkach): oferta z ceną **poniżej** tej kwoty jest traktowana jak oferta bez ceny - dostaje szacunek
    (cena z oferty zostaje w ``price_eur``); gdy szacunku nie da się policzyć (FTL, brak pasującej reguły, minimum reguły) albo nie jest wyższy od ceny
    z oferty, zostaje cena z oferty."""
    df = orders.copy()
    used, kind, note, rule_names = [], [], [], []
    for (_, row), ftl in zip(df.iterrows(), is_ftl(df)):
        offer = row["price_eur"]
        low = _low_offer(offer, enabled, min_offer_eur)
        if pd.notna(offer) and not low:
            used.append(float(offer)), kind.append("oferta"), note.append(""), rule_names.append("")
            continue
        prefix = _low_note(offer, min_offer_eur) if low else ""

        def keep_offer() -> bool:                           # niska cena z oferty, a szacunku nie ma: zostaje cena z oferty
            if not low:
                return False
            used.append(float(offer)), kind.append("oferta"), note.append(""), rule_names.append("")
            return True
        if ftl:                           # FTL (cały pojazd): ceny szacunkowe za LDM nie mają sensu - wyłączone
            if not keep_offer():
                used.append(float("nan")), kind.append("brak"), note.append("FTL: bez ceny szacunkowej"), rule_names.append("")
            continue
        if enabled and short is not None:
            km = _offer_km(row)
            hit = short.applies(float(row["ldm"]), km)
            if hit and not (low and hit[0] <= float(offer) + 1e-9):          # szacunek nie obniża niskiej ceny z oferty: wtedy zostaje cena z oferty
                price, tier_label = hit
                used.append(price), kind.append("szacunek"), note.append(prefix + short.describe(row["ldm"], km, tier_label, price, "oferta"))
                rule_names.append(f"{short.label} · {tier_label}")
                continue
            if hit:
                keep_offer()
                continue
        matches = _matching(row, rules) if enabled else []
        if not matches:
            if not keep_offer():
                used.append(float("nan")), kind.append("brak"), note.append("brak ceny w ofercie i pasującej reguły szacunku"), rule_names.append("")
            continue
        rule = max(matches, key=lambda r: r.eur_per_ldm)
        est = round(float(row["ldm"]) * rule.eur_per_ldm, 2)
        way = f"zał. {row['start_country']} → rozł. {row['end_country']}"
        if est + 1e-9 >= rule.min_revenue_eur and not (low and est <= float(offer) + 1e-9):          # szacunek nie obniża niskiej ceny z oferty
            used.append(est), kind.append("szacunek"), rule_names.append(rule.label)
            note.append(prefix + f"Szacunek wg reguły „{rule.label}” ({way}): {_g(float(row['ldm']))} LDM × {_g(rule.eur_per_ldm)} EUR/LDM = {_eur(est)} EUR "
                        f"(minimum reguły {_eur(rule.min_revenue_eur)} EUR).")
        elif not keep_offer():
            used.append(float("nan")), kind.append("brak"), rule_names.append(rule.label)
            note.append(f"Reguła „{rule.label}” ({way}): szacunek {est:.0f} EUR poniżej minimum {rule.min_revenue_eur:.0f} EUR - bez ceny.")
    df["price_used_eur"], df["price_kind"], df["price_note"], df["price_rule"] = used, kind, note, rule_names
    return df


def short_rule_candidates(orders: pd.DataFrame, use_estimates: bool, short: ShortRule | None, min_offer_eur: float = 0.0) -> pd.Series:
    """Oferty, którym osobne szacowanie krótkich tras może jeszcze nadać cenę, ale ich odległość trzeba dopiero ustalić z położenia kodów:
    bez ceny w ofercie (albo z ceną poniżej ``min_offer_eur``), bez dystansu w ofercie, nie FTL, LDM w przedziale reguły, a jedynym powodem
    wykluczenia jest brak ceny."""
    if not use_estimates or short is None or not short.enabled or orders.empty:
        return pd.Series(False, index=orders.index)
    no_dist = orders["distance_km"].isna() | (orders["distance_km"] <= 0)
    tier_ok = pd.Series([short.tier(float(x)) is not None for x in orders["ldm"]], index=orders.index)
    price_only = orders["exclusion"].eq("") | orders["exclusion"].str.startswith("bez ceny")
    no_price = orders["price_eur"].isna()
    if min_offer_eur and min_offer_eur > 0:
        no_price = no_price | (orders["price_eur"] < min_offer_eur - 1e-9)
    return no_price & no_dist & ~is_ftl(orders) & tier_ok & price_only


def apply_short_rule_by_distance(orders: pd.DataFrame, candidates: pd.Series, short: ShortRule, min_offer_eur: float = 0.0) -> pd.DataFrame:
    """Drugi przebieg po ustaleniu położenia: kandydaci (``short_rule_candidates``) z odległością szacunkową ``distance_est_km`` do
    ``max_km`` dostają cenę z reguły krótkich tras - także wtedy, gdy wcześniej dostali szacunek wg kraju albo zostali wykluczeni
    jako „bez ceny” (z wykluczenia zdejmujemy tylko ten powód, pozostałe, np. duplikat, zostają)."""
    df = orders.copy()
    price, kind, note, rule_names, excl = (df[c].tolist() for c in ("price_used_eur", "price_kind", "price_note", "price_rule", "exclusion"))
    for i, (idx, ok) in enumerate(zip(df.index, candidates.tolist())):
        if not ok:
            continue
        km = df.at[idx, "distance_est_km"]
        hit = short.applies(float(df.at[idx, "ldm"]), km)
        if not hit:
            continue
        p, tier_label = hit
        low = _low_offer(df.at[idx, "price_eur"], True, min_offer_eur)                  # oferta z niską ceną: szacunek zastępuje cenę z oferty
        if low and p <= float(df.at[idx, "price_eur"]) + 1e-9:                          # ...ale tylko, gdy jest od niej wyższy
            continue
        price[i], kind[i], note[i] = p, "szacunek", (_low_note(df.at[idx, "price_eur"], min_offer_eur) if low else "") \
            + short.describe(df.at[idx, "ldm"], km, tier_label, p, "szac.")
        if "geo_precise" in df.columns and not bool(df.at[idx, "geo_precise"]):       # kod bez dokładnej lokalizacji: odległość jest tylko orientacyjna
            note[i] += " Uwaga: położenie co najmniej jednego kodu jest przybliżone, więc odległość (i próg 300 km) jest orientacyjna."
        rule_names[i] = f"{short.label} · {tier_label}"
        excl[i] = ", ".join(x for x in split_reasons(excl[i]) if not x.startswith("bez ceny"))
    df["price_used_eur"], df["price_kind"], df["price_note"], df["price_rule"], df["exclusion"] = price, kind, note, rule_names, excl
    return df


_REASON_SEP = re.compile(r", (?![^()]*\))")        # przecinek ze spacją poza nawiasem


def split_reasons(text) -> list[str]:
    """Powody wykluczenia z kolumny ``exclusion`` (rozdzielone „, ”). Przecinki w nawiasach należą do jednego powodu - np. „bez ceny: szacunek ... (883 EUR = paliwo 197 + praca 600
    + myto 86, 430 km)” albo „duplikat T1 (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do 200 km)” - więc nie rozcinamy ich (dawniej podsumowanie
    liczyło „430 km)” albo „LDM” jako osobne powody)."""
    return [r for r in _REASON_SEP.split(str(text or "")) if r]


def limit_estimates_by_cost(orders: pd.DataFrame, distance_km, cost, max_ratio: float = 2.0) -> pd.DataFrame:
    """Cena szacunkowa jest używana tylko wtedy, gdy przychód nie przekracza ``max_ratio`` kosztów zlecenia (czyli koszt
    stanowi co najmniej 1/max_ratio przychodu: dla 2,0 - minimum 50%). Koszt zlecenia = koszt przejazdu jego dystansu
    z dwoma przystankami (``costs.operating_cost``): **paliwo + dni pracy + opłaty drogowe**; przeprawy (prom, Eurotunel, płatne tunele)
    nie wchodzą do tego kosztu, bo nie są liczone per kilometr. **Dni pracy liczą się proporcjonalnie do godzin (minimum jeden dzień), bez
    zaokrąglania w górę**: zlecenie w wariancie dzieli dni auta z innymi, więc zaokrąglenie 10,6 h do dwóch pełnych dni (430 km) zawyżało
    koszt o ponad połowę i przepuszczało szacunki ok. 4 EUR/km. Zbyt „zyskowny” szacunek jest odrzucany jak brak ceny (z rozbiciem
    kosztu w opisie), podobnie szacunek, którego nie da się sprawdzić z braku dystansu. Ceny z ofert i zlecenia już wykluczone z innego
    powodu nie podlegają temu filtrowi. ``max_ratio`` <= 0 wyłącza filtr."""
    if max_ratio <= 0 or orders.empty:
        return orders
    from .costs import operating_cost
    df = orders.copy()
    price, kind, note, excl = (df[c].tolist() for c in ("price_used_eur", "price_kind", "price_note", "exclusion"))
    rule = df["price_rule"].tolist() if "price_rule" in df.columns else None
    offer = df["price_eur"].tolist() if "price_eur" in df.columns else [float("nan")] * len(df)
    for i, (p, k, d) in enumerate(zip(price, kind, pd.Series(distance_km).reindex(df.index).tolist())):
        if k != "szacunek" or excl[i] or pd.isna(p):
            continue
        if pd.isna(d) or d <= 0:
            why = "szacunek bez znanego dystansu - nie da się sprawdzić, czy cena jest realna"
        else:
            c = operating_cost(float(d), 2, cost, round_days=False)
            if p <= max_ratio * c["total"] + 1e-9:
                continue
            why = (f"szacunek {p:.0f} EUR to ponad {_g(max_ratio)} x koszt zlecenia ({c['total']:.0f} EUR = paliwo {c['fuel']:.0f} + "
                   f"praca {c['labor']:.0f} + myto {c['tolls']:.0f}, {d:.0f} km)")
        if pd.notna(offer[i]):                          # szacunek zastąpił niską cenę z oferty, ale nie przeszedł limitu: zostaje cena z oferty
            price[i], kind[i], note[i] = float(offer[i]), "oferta", ""
            if rule is not None:
                rule[i] = ""
            continue
        price[i], kind[i], note[i] = float("nan"), "brak", why
        excl[i] = (f"{excl[i]}, " if excl[i] else "") + "bez ceny: " + why
    df["price_used_eur"], df["price_kind"], df["price_note"], df["exclusion"] = price, kind, note, excl
    if rule is not None:
        df["price_rule"] = rule
    return df
