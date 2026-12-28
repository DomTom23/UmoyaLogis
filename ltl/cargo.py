"""Reguły ładunku: przelicznik ton na LDM, zaznaczanie ciężkich ofert i limity zestawu.

* **Przelicznik 1 LDM = 1,75 t** (``t_per_ldm``): gdy waga nie zgadza się z LDM, czyli na 1 LDM przypada więcej niż 1,75 t,
  ładunek zajmuje tyle miejsca, ile wynika z jego masy: **LDM = tony / 1,75**. Gdy LDM z oferty jest większy niż wynika z wagi
  (lekki, ale objętościowy ładunek), zostaje wartość z oferty - metry ładowne to miejsce na podłodze, nie można ich „odjąć”.
  Rozbieżność do 2% (``TOLERANCE``) uznajemy za zgodną, dzięki czemu pełna naczepa 24 t / 13,6 LDM (1,76 t/LDM) nie zmienia się
  na 13,71 LDM. Brakujące LDM albo wagę uzupełnia ten sam przelicznik.
* **Ciężka oferta** (więcej niż ``warn_t_per_ldm`` = 1,5 t na 1 LDM) **nie jest wykluczana** - jest tylko zaznaczana (kolumny
  ``heavy`` i ``t_per_ldm``; w tabelach jasna czerwień), żeby było widać, że waga jest duża jak na tyle metrów. Zaznaczane są tylko oferty
  częściowe (LTL): pełna naczepa (typ FTL albo więcej niż 11,9 LDM) ma z natury ok. 1,76 t na LDM, więc zaznaczanie jej nic by nie mówiło.
* **Zamieniona waga i LDM** (``fix_swapped``): gdy LDM z oferty przekracza limit zestawu, a waga mieści się w limicie LDM (typowo Timocom: „24 LDM /
  13,6 t” zamiast „13,6 LDM / 24 t” - kolejność kolumn rozpoznawana po pozycji), obie wartości zamieniamy miejscami i oznaczamy ofertę (kolumna ``swapped``,
  ostrzeżenie w ``quality_note``). Dotyczy tylko oferty, w której nowy LDM i nowa waga mieszczą się w limitach zestawu.
* **Limity zestawu** (``max_ldm`` = 15,6 LDM, ``max_weight_t`` = 26 t): tyle może być na naczepie w każdym punkcie trasy; pojedyncza
  oferta ponad limit ma status „Za duże dla naczepy”. Limity sprawdzamy na bieżąco (z ustawień), więc zmiana ustawienia działa
  od razu także na już wczytane oferty.

Moduł jest czysty (bez interfejsu): używają go parsery, potok analizy zleceń, optymalizator i Kalkulator.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

T_PER_LDM = 1.75                  # 1 LDM = 1,75 t
HEAVY_T_PER_LDM = 1.5             # powyżej tylu ton na 1 LDM oferta jest zaznaczana jako ciężka
MAX_LDM = 15.6                    # limit zestawu: metry ładowne
MAX_T = 26.0                      # limit zestawu: tony
STD_LDM = 13.6                    # zwykła naczepa: więcej (do limitu zestawu) liczymy, ale z informacją
STD_T = 24.0
TOO_BIG = "Za duże dla naczepy"   # status oferty ponad limit zestawu
EPS = 1e-9
TOLERANCE = 0.02                  # rozbieżność wagi z LDM do 2% uznajemy za zgodną (pełna naczepa 24 t / 13,6 LDM to 1,76 t/LDM i zostaje bez zmian)
MIN_GUESSED_LDM = 0.4             # ładunek bez podanego LDM zajmuje co najmniej jedną europaletę (60 kg to nie 0,03 LDM)
MIN_T_PER_LDM = 0.5               # mniejszy przelicznik uznajemy za błąd ustawienia (reguła wyłączona)
MAX_SANE_LDM = 100.0              # tabela zleceń nie przyjmuje większych LDM (patrz ``sim_service.sanitize_orders``)

_NOTE_WEIGHT = re.compile(r"^waga [0-9.]+ t > [0-9.]+ t$")      # notatki o przekroczeniu limitu zapisane przy wczytaniu (z dawnych limitów)
_NOTE_LDM = re.compile(r"^LDM [0-9.]+ > [0-9.]+$")
_NOTE_SWAP = re.compile(r"^waga i LDM zamienione")


@dataclass(frozen=True)
class CargoRules:
    """Reguły ładunku z ustawień (0 przy ``t_per_ldm`` / ``warn_t_per_ldm`` = reguła wyłączona)."""
    t_per_ldm: float = T_PER_LDM
    warn_t_per_ldm: float = HEAVY_T_PER_LDM
    max_ldm: float = MAX_LDM
    max_weight_t: float = MAX_T
    fix_swapped: bool = True          # zamieniaj miejscami wagę i LDM, gdy LDM jest ponad limit, a waga mieści się w limicie LDM
    std_ldm: float = STD_LDM          # zwykła naczepa; ładunek między nią a limitem zestawu jest tylko oznaczony (``over_std_reason``)
    std_weight_t: float = STD_T


def _g(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def over_std_reason(ldm, weight_t, rules: "CargoRules | None" = None) -> str:
    """Czym ładunek (zlecenie albo suma na naczepie) przekracza zwykłą naczepę, np. „15,34 LDM (zwykła naczepa 13,6)”; pusty tekst = mieści się."""
    rules = rules or CargoRules()
    parts = []
    for value, std, unit in ((ldm, rules.std_ldm, "LDM"), (weight_t, rules.std_weight_t, "t")):
        if value is not None and pd.notna(value) and float(value) > std + 0.005:
            parts.append(f"{_g(round(float(value), 2))} {unit} (zwykła naczepa {_g(std)})")
    return ", ".join(parts)


def ldm_from_weight(weight_t: float, t_per_ldm: float = T_PER_LDM, cap: float = STD_LDM) -> float:
    """LDM wynikające z wagi (tony / przelicznik), do 2 miejsc po przecinku jak w tabeli zleceń. Najwyżej ``cap`` (długość zwykłej naczepy): 24 t bez podanego
    LDM to pełna naczepa 13,6 LDM, a nie 13,71 - przelicznik mówi o miejscu na podłodze, a nadwagę pilnuje osobno limit ton."""
    return min(round(float(weight_t) / float(t_per_ldm), 2), float(cap))


def described_ldm(description) -> tuple[float, str]:
    """(LDM, skąd) z opisu: liczba palet („13 ep” x 0,4) albo wymiary sztuk; (0, "") = opis nic nie mówi."""
    from .needs import PALLET_LDM, pallets
    from .offer_text import ldm_from_dimensions
    text = str(description or "")
    if not text:
        return 0.0, ""
    n, dims = pallets(text), ldm_from_dimensions(text) or 0.0
    by_pallets = min(round(n * PALLET_LDM, 2), STD_LDM)
    if by_pallets >= dims and n:
        return by_pallets, f"{n} pal. × {_g(PALLET_LDM)}"
    return (min(dims, STD_LDM), "wymiary z opisu") if dims else (0.0, "")


def weight_from_ldm(ldm: float, t_per_ldm: float = T_PER_LDM) -> float:
    return round(float(ldm) * float(t_per_ldm), 2)


def effective_ldm(ldm: float | None, weight_t: float | None, t_per_ldm: float = T_PER_LDM) -> float | None:
    """LDM po przeliczeniu wg wagi: większe z (LDM z oferty, waga / przelicznik). Bez wagi albo przelicznika zostaje LDM z oferty."""
    have_l = ldm is not None and ldm == ldm and ldm > 0
    have_w = weight_t is not None and weight_t == weight_t and weight_t > 0
    if not t_per_ldm or t_per_ldm <= 0 or not have_w:
        return float(ldm) if have_l else None
    by_weight = ldm_from_weight(weight_t, t_per_ldm)
    if not have_l:
        return by_weight
    return by_weight if by_weight > round(float(ldm), 2) * (1 + TOLERANCE) + EPS else float(ldm)


def t_per_ldm_of(weight_t: float | None, ldm: float | None) -> float | None:
    """Ile ton przypada na 1 LDM (None, gdy brak danych)."""
    if weight_t is None or ldm is None or weight_t != weight_t or ldm != ldm or ldm <= 0:
        return None
    return float(weight_t) / float(ldm)


def is_heavy(weight_t: float | None, ldm: float | None, warn: float = HEAVY_T_PER_LDM, load_type: str = "") -> bool:
    """Czy waga jest duża jak na tyle LDM: więcej niż ``warn`` t na 1 LDM (0 = zaznaczanie wyłączone). Oferty FTL (typ FTL albo LDM powyżej progu FTL) nie są
    zaznaczane - pełna naczepa to z natury ok. 1,76 t/LDM."""
    from .eligibility import FTL_MIN_LDM
    if str(load_type or "").strip().upper() == "FTL" or (ldm is not None and ldm == ldm and ldm > FTL_MIN_LDM):
        return False
    r = t_per_ldm_of(weight_t, ldm)
    return bool(warn and warn > 0 and r is not None and r > warn + EPS)


def heavy_text(weight_t: float | None, ldm: float | None, warn: float = HEAVY_T_PER_LDM, ldm_orig: float | None = None,
               t_per_ldm: float = T_PER_LDM, load_type: str = "") -> str:
    """Opis ciężkiej oferty do podpowiedzi w tabelach (pusty, gdy oferta nie jest ciężka)."""
    r = t_per_ldm_of(weight_t, ldm)
    if r is None or not is_heavy(weight_t, ldm, warn, load_type):
        return ""
    txt = f"Ciężki ładunek: {r:.2f} t na 1 LDM (norma do {_g(warn)} t/LDM). Oferta nie jest wykluczana - tylko zaznaczona."
    if ldm_orig is not None and ldm_orig == ldm_orig and abs(float(ldm_orig) - float(ldm)) > 1e-9:
        txt += f" LDM przeliczone z wagi: {_g(float(ldm_orig))} → {_g(float(ldm))} ({_g(float(weight_t))} t ÷ {_g(t_per_ldm)} t/LDM)."
    return txt


def looks_swapped(weight_t, ldm, rules: CargoRules) -> bool:
    """Czy waga i LDM wyglądają na zamienione miejscami: LDM ponad limit zestawu, a waga w limicie LDM (np. LDM 24 / waga 13,6), przy czym po zamianie
    obie wartości mieszczą się w limitach (nowa waga = stary LDM <= limit wagi)."""
    if not rules.fix_swapped:
        return False
    try:
        w, l = float(weight_t), float(ldm)
    except (TypeError, ValueError):
        return False
    if w != w or l != l or w <= 0 or l <= 0:
        return False
    return l > rules.max_ldm + EPS and w <= rules.max_ldm + EPS and l <= rules.max_weight_t + EPS


def swap_text(weight_t, ldm, rules: CargoRules) -> str:
    """Ostrzeżenie o zamienionej wadze i LDM (w ``weight_t`` i ``ldm`` są już wartości po zamianie)."""
    return (f"Waga i LDM zamienione miejscami: w ofercie LDM {_g(float(weight_t))} ponad limit {_g(rules.max_ldm)} przy wadze {_g(float(ldm))} t - "
            f"przyjęto LDM {_g(float(ldm))} i wagę {_g(float(weight_t))} t. Sprawdź w ofercie.")


def too_big(weight_t, ldm, rules: CargoRules) -> bool:
    """Czy pojedyncza oferta przekracza limity zestawu (waga albo LDM)."""
    return bool((weight_t is not None and weight_t == weight_t and weight_t > rules.max_weight_t + EPS)
                or (ldm is not None and ldm == ldm and ldm > rules.max_ldm + EPS))


def apply_cargo_rules(orders: pd.DataFrame, rules: CargoRules) -> pd.DataFrame:
    """Stosuje reguły ładunku do tabeli zleceń (kolumny ``ldm``, ``weight_t``, ``status``, ``defaults_used``):

    1. LDM = max(LDM z oferty, waga / przelicznik) - przeliczone wiersze mają w ``ldm_orig`` wartość z oferty i notatkę w ``defaults_used``;
    2. ``t_per_ldm`` (ile ton na 1 LDM po przeliczeniu) i ``heavy`` (więcej niż ``warn_t_per_ldm``, nie dla FTL) - tylko do zaznaczania, nic nie wyklucza;
    3. status „Za duże dla naczepy” wg bieżących limitów zestawu (dawny status z innymi limitami jest poprawiany w obie strony).
    Ceny, FTL i szacunki liczone dalej widzą już przeliczone LDM."""
    df = orders.copy()
    if df.empty:
        for c, v in (("t_per_ldm", float("nan")), ("heavy", False), ("ldm_orig", float("nan")), ("swapped", False), ("quality_note", "")):
            df[c] = v
        return df
    ldm = pd.to_numeric(df["ldm"], errors="coerce")
    wt = pd.to_numeric(df["weight_t"], errors="coerce")
    swapped = pd.Series([looks_swapped(w, l, rules) for w, l in zip(wt, ldm)], index=df.index, dtype=bool)
    if swapped.any():                                   # waga i LDM zamienione miejscami (przed wszystkimi regułami, żeby dalej liczyć już na poprawnych wartościach)
        ldm, wt = ldm.where(~swapped, wt), wt.where(~swapped, ldm)
        df["weight_t"], df["ldm"] = wt, ldm
    df["swapped"] = swapped
    tpl = float(rules.t_per_ldm or 0.0)
    guessed: dict = {}                                  # LDM, którego oferta nie podała (wczytanie wyliczyło go z samej wagi): (lepsza wartość, skąd)
    if tpl > 0:
        notes0 = df["defaults_used"].fillna("").astype(str) if "defaults_used" in df.columns else pd.Series("", index=df.index)
        desc0 = df["description"].fillna("") if "description" in df.columns else pd.Series("", index=df.index)
        raw_by_weight = (wt / tpl).round(2)
        for idx in df.index[(wt > 0) & (wt <= rules.max_weight_t + EPS) & ((ldm - raw_by_weight).abs() < 0.006)]:
            value, src = described_ldm(desc0.at[idx])
            low = float(ldm.at[idx])
            if value > low * (1 + TOLERANCE) + EPS:
                guessed[idx] = (value, src)
            elif low > rules.std_ldm + EPS:             # 24 t bez LDM: zwykła, pełna naczepa (nie „13,71 LDM”, które wyglądałoby na ładunek ponad naczepę)
                guessed[idx] = (float(rules.std_ldm), "pełna naczepa")
            elif low < MIN_GUESSED_LDM and "LDM" in notes0.at[idx].split(", "):
                guessed[idx] = (MIN_GUESSED_LDM, "najmniej jedna paleta")
        by_weight = (wt / tpl).round(2).clip(upper=float(rules.std_ldm))
        need = wt.gt(0) & wt.le(rules.max_weight_t + EPS) & (ldm.isna() | ldm.le(0) | by_weight.gt(ldm.round(2) * (1 + TOLERANCE) + EPS))    # waga ponad limit (pomyłka?): bez przeliczania
        eff = ldm.where(~need, by_weight.clip(upper=MAX_SANE_LDM))        # górna granica jak przy czyszczeniu danych z przeglądarki (absurdalna waga)
        changed = need & eff.notna()
        for idx, (value, _) in guessed.items():
            eff.at[idx] = value
            changed.at[idx] = True
    else:
        eff, changed = ldm, pd.Series(False, index=df.index)
    ratio = (wt / eff.where(eff > 0)).where(wt.notna())
    warn = float(rules.warn_t_per_ldm or 0.0)
    df["ldm_orig"] = ldm.where(changed & ~changed.index.isin(list(guessed)))       # wartość z oferty; LDM domyślony przy wczytaniu nią nie jest
    df["ldm"] = eff
    df["t_per_ldm"] = ratio.round(2)
    from .eligibility import is_ftl
    df["heavy"] = ((ratio > warn + EPS) & ~is_ftl(df)) if warn > 0 else False        # tylko oferty częściowe (pełna naczepa ma z natury ok. 1,76 t/LDM)
    df["heavy"] = df["heavy"].fillna(False).astype(bool)

    big = (wt > rules.max_weight_t + EPS) | (eff > rules.max_ldm + EPS)
    status = df["status"].tolist() if "status" in df.columns else [""] * len(df)
    notes = df["defaults_used"].fillna("").astype(str).tolist() if "defaults_used" in df.columns else [""] * len(df)
    price = pd.to_numeric(df["price_eur"], errors="coerce") if "price_eur" in df.columns else pd.Series(float("nan"), index=df.index)
    quality = df["quality_note"].fillna("").astype(str).tolist() if "quality_note" in df.columns else [""] * len(df)
    for i, idx in enumerate(df.index):
        tokens = [t for t in notes[i].split(", ") if t and not _NOTE_WEIGHT.match(t) and not _NOTE_LDM.match(t) and not _NOTE_SWAP.match(t)]
        if bool(swapped.at[idx]):
            msg = swap_text(wt.at[idx], ldm.at[idx], rules)
            tokens.append(f"waga i LDM zamienione (z oferty: LDM {_g(float(wt.at[idx]))}, waga {_g(float(ldm.at[idx]))} t)")
            quality[i] = " ".join(x for x in (quality[i], msg) if x)
        if idx in guessed:
            tokens = [t for t in tokens if t != "LDM"]
            tokens.append(f"LDM nie podany w ofercie: {_g(guessed[idx][0])} ({guessed[idx][1]})")
        elif bool(changed.at[idx]):
            o = ldm.at[idx]
            tokens.append((f"LDM {_g(float(o))} → {_g(float(eff.at[idx]))}" if pd.notna(o) and o > 0 else f"LDM z wagi: {_g(float(eff.at[idx]))}")
                          + f" (waga {_g(float(wt.at[idx]))} t ÷ {_g(tpl)} t/LDM)")
        if bool(big.at[idx]):
            if wt.at[idx] > rules.max_weight_t + EPS:
                tokens.append(f"waga {float(wt.at[idx]):g} t > {rules.max_weight_t:g} t")
            if eff.at[idx] > rules.max_ldm + EPS:
                tokens.append(f"LDM {float(eff.at[idx]):g} > {rules.max_ldm:g}")
            status[i] = TOO_BIG
        elif status[i] == TOO_BIG:                         # limit się zmienił: oferta już się mieści
            status[i] = "OK" if pd.notna(price.at[idx]) else "Do negocjacji"
        notes[i] = ", ".join(tokens)
    if "status" in df.columns:
        df["status"] = status
    if "defaults_used" in df.columns:
        df["defaults_used"] = notes
    df["quality_note"] = quality
    return df
