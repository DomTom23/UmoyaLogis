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
