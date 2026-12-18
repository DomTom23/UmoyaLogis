"""Ręczna zmiana wariantu: wariant dla DOWOLNEGO zestawu zleceń z listy wyszukiwania (dodane albo usunięte zlecenia), z kolejnością punktów wybraną tak samo jak
w optymalizatorze (limit LDM/t w każdym punkcie, okna czasowe, start pojazdu i punkty dodatkowe). Moduł jest czysty (bez interfejsu)."""
from __future__ import annotations

import dataclasses

import pandas as pd

from .optimizer import OptimizerParams, Stop, TimeCtx, Variant, find_best_combinations

BIG_DETOUR_KM = 1_000_000.0


def build_variant(orders: pd.DataFrame, ids: list[str], cost, opt: OptimizerParams, origin: Stop | None = None, waypoints: tuple = (),
                  forced_ids: tuple = (), time_ctx: TimeCtx | None = None, end: Stop | None = None) -> tuple[Variant | None, str]:
    """(wariant z dokładnie tymi zleceniami, komunikat). ``orders`` = tabela zleceń wyszukiwania (z współrzędnymi i ``price_eur`` = cena użyta). Limity objazdu,
    różnicy dat załadunku i zapory przed duplikatami nie obowiązują (zestaw wybrał użytkownik), a limit zestawu na naczepie i okna czasowe - tak. ``forced_ids`` =
    zlecenia obowiązkowe (własne i posiadane), które muszą zostać w wariancie. Bez wariantu zwraca (None, powód po polsku)."""
    ids = list(dict.fromkeys(str(i) for i in ids))
    have = set(orders["id"])
    missing = [i for i in ids if i not in have]
    if missing:
        return None, f"Zlecenia {', '.join(missing)} nie ma już w wyszukiwaniu (usunięte albo wykluczone)."
    forced = tuple(i for i in forced_ids if i in ids)
    market = [i for i in ids if i not in forced]
    if not market:
        return None, "W wariancie musi zostać co najmniej jedno zlecenie z giełdy (poza obowiązkowymi)."
    sub = orders[orders["id"].isin(ids)]
    if len(sub) < 2 and not forced:                    # optymalizator potrzebuje co najmniej dwóch zleceń na wejściu: dokładamy dowolne inne (nie będzie w wyniku)
        extra = orders[~orders["id"].isin(ids)].head(1)
        if extra.empty:
            return None, "Do policzenia wariantu potrzebne są co najmniej dwa zlecenia w wyszukiwaniu."
        sub = pd.concat([sub, extra])
    relaxed = dataclasses.replace(opt, max_detour_km=BIG_DETOUR_KM, hard_cap_orders=max(len(market), 2), max_load_date_gap_days=None, dup_radius_km=0.0,
                                  top_n=100_000, allow_single=True, candidate_limit=max(len(sub), 2), max_evaluations=2_000_000)
    variants, _stats = find_best_combinations(sub.reset_index(drop=True), cost, relaxed, origin, waypoints, forced, time_ctx, end)
    want = set(ids)
    best = next((v for v in variants if set(v.order_ids) == want), None)
    if best is not None:
        return best, ""
    ldm, wt = float(sub.loc[sub["id"].isin(ids), "ldm"].sum()), float(sub.loc[sub["id"].isin(ids), "weight_t"].sum())
    why = "taki zestaw nie mieści się na naczepie w żadnej kolejności (limit LDM / t w każdym punkcie trasy)"
    if time_ctx is not None and time_ctx.params.enabled:
        why += " albo w oknach czasowych ofert (wyłącz „Uwzględniaj okna czasowe” w ustawieniach, żeby to sprawdzić)"
    return None, f"Nie da się ułożyć trasy dla zestawu {' + '.join(ids)}: {why}. Razem {ldm:g} LDM, {wt:g} t."


def reorder_stops(variant: Variant, spec: list[dict], orders: pd.DataFrame, max_ldm: float, max_weight_t: float) -> tuple[Variant | None, str]:
    """Ręczna kolejność przystanków wariantu (przeciąganie w „Przebiegu krok po kroku”): ``spec`` = lista ``{"kind", "order_id"}`` w żądanej kolejności, dokładnie te same przystanki
    co w wariancie. Start pojazdu zostaje pierwszy, powrót ostatni; każde zlecenie musi mieć załadunek przed rozładunkiem, a naczepa w żadnym punkcie nie może przekroczyć limitu
    LDM / t. Okna czasowe nie są warunkiem - wariant z przekroczonym terminem dostaje ostrzeżenie w harmonogramie, bo to użytkownik wybrał kolejność. Zwraca (nowy wariant, komunikat)."""
    have = [(s.kind, str(s.order_id)) for s in variant.stops]
    want = [(str(x.get("kind")), str(x.get("order_id"))) for x in (spec or []) if isinstance(x, dict)]
    if sorted(want) != sorted(have):
        return None, "Lista przystanków nie pasuje do tego wariantu (odśwież widok i spróbuj jeszcze raz)."
    if have[0][0] == "S" and want[0] != have[0]:
        return None, "Start pojazdu zostaje na początku trasy."
    if have[-1][0] == "R" and want[-1] != have[-1]:
        return None, "Powrót zostaje na końcu trasy."
    pos = {k: i for i, k in enumerate(want)}
    for kind, oid in want:
        if kind == "U" and ("L", oid) in pos and pos[("L", oid)] > pos[(kind, oid)]:
            return None, f"Zlecenie {oid}: rozładunek nie może być przed załadunkiem."
    by_id = orders.set_index("id")
    cur_l = cur_w = peak_l = peak_w = 0.0
    for kind, oid in want:
        if kind not in ("L", "U") or oid not in by_id.index:
            continue
        sign = 1.0 if kind == "L" else -1.0
        cur_l += sign * float(by_id.at[oid, "ldm"])
        cur_w += sign * float(by_id.at[oid, "weight_t"])
        peak_l, peak_w = max(peak_l, cur_l), max(peak_w, cur_w)
        if cur_l > max_ldm + 1e-9 or cur_w > max_weight_t + 1e-9:
            return None, (f"Po załadunku {oid} na naczepie byłoby {cur_l:g} LDM / {cur_w:g} t - ponad limit {max_ldm:g} LDM / {max_weight_t:g} t. "
                          "Rozładuj wcześniej inne zlecenie.")
    by_key = {(s.kind, str(s.order_id)): s for s in variant.stops}
    return dataclasses.replace(variant, stops=[by_key[k] for k in want], peak_ldm=peak_l, peak_weight_t=peak_w), ""
