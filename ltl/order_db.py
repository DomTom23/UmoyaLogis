"""Jedna baza zleceń: poprawka zlecenia po stałym identyfikatorze (``uid``) trafia do wszystkich miejsc, w których to zlecenie leży.

Zlecenie ma kilka kopii: historia ofert (``offer_history``), zapisane tabele (``saved_orders``), pula z ostatniego wyszukiwania (``pool_orders``), wczytane
oferty stanu roboczego Symulatora (``sim_ws:<format>``) i plany tras w Kalkulatorze (``variants``). ``uid`` = odcisk pierwotnej oferty
(``Store.order_uid``) - przeżywa edycje wartości, więc kopie da się znaleźć mimo zmienionych kodów i cen (numery T1, M1 powtarzają się między wczytaniami).

Zasady: (1) poprawka obejmuje tylko wspólne fakty o zleceniu (``EDIT_FIELDS``); dyspozytor, płatności, dodatkowe wynagrodzenie, anulowanie i uwaga zostają
tylko w planie trasy; (2) trasy zakończone są zamrożone (archiwum) - nie zmieniamy ich; (3) wywołujący zmienia swoją kopię sam (``skip_*``), tu dochodzą
pozostałe; (4) każda zmiana trafia do dziennika (``order_changes``: kto, kiedy, skąd, co było, co jest)."""
from __future__ import annotations

import math
from typing import Callable

import pandas as pd

from . import cargo as cargo_rules
from . import workspace as ws
from .geo import ROAD_FACTOR, haversine_km
from .storage import Store

EDIT_FIELDS = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
               "load_date", "unload_date", "ldm", "weight_t", "price_eur", "distance_km")
TEXT_FIELDS = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city")
LOCATION_FIELDS = ("start_country", "start_postal", "end_country", "end_postal")
Geocode = Callable[[str, str], tuple]


def clean_fields(fields: dict) -> dict:
    """Waliduje i ujednolica poprawkę (te same reguły co edycja w tabeli puli). Rzuca ``ValueError`` z komunikatem po polsku."""
    out: dict = {}
    for k, v in (fields or {}).items():
        if k not in EDIT_FIELDS:
            continue
        if k in TEXT_FIELDS:
            out[k] = str(v or "").strip()
            if k.endswith("country"):
                out[k] = out[k].upper()
        elif k in ("load_date", "unload_date"):
            out[k] = ws._iso(v)
        else:
            out[k] = ws._num(v)
    if not out:
        raise ValueError("Brak pól do zmiany.")
    for k in ("ldm", "weight_t"):
        if k in out and not (out[k] and out[k] > 0):
            raise ValueError("LDM i waga muszą być większe od zera.")
    for k in ("price_eur", "distance_km"):
        if k in out and out[k] is not None and out[k] < 0:
            raise ValueError("Cena i dystans nie mogą być ujemne.")
    for side in ("start", "end"):
        if f"{side}_country" in out or f"{side}_postal" in out:
            c, p = out.get(f"{side}_country"), out.get(f"{side}_postal")
            if (c is not None and (len(c) != 2 or not c.isalpha())) or (p is not None and not p):
                raise ValueError("Podaj dwuliterowy kod kraju i kod pocztowy.")
    return out


def _effective_ldm(ldm, weight, t_per_ldm: float | None):
    """LDM po przeliczeniu wg wagi (1 LDM = ``t_per_ldm`` t): waga większa niż wynika z LDM podnosi LDM."""
    if not t_per_ldm or not weight:
        return ldm
    fixed = cargo_rules.effective_ldm(ldm, weight, t_per_ldm)
    return ldm if fixed is None else fixed


def _target_patch(kind: str, row: dict, fields: dict, t_per_ldm: float | None, coords: dict, haversine: bool = False) -> dict:
    """Poprawka dla jednej kopii zlecenia. ``kind``: history | saved (źródło, wartości jak podano), pool | plan | workspace (stan zależny od analizy)."""
    patch = dict(fields)
    if "load_date" in fields:                                    # zmiana daty unieważnia okno godzinowe z oferty
        patch["load_from"] = patch["load_to"] = None
    if "unload_date" in fields:
        patch["unload_from"] = patch["unload_to"] = None
    if kind in ("pool", "plan") and ("ldm" in fields or "weight_t" in fields):      # LDM w planie i puli jest już po przeliczeniu wg wagi
        ldm = fields.get("ldm", row.get("ldm"))
        patch["ldm"] = _effective_ldm(ldm, fields.get("weight_t", row.get("weight_t")), t_per_ldm)
        if kind == "pool":
            patch["swapped"] = False                              # ręcznie poprawione: ostrzeżenie o zamianie z analizy przestaje być aktualne
    if kind == "workspace" and "price_eur" in fields and not fields["price_eur"]:
        patch["price_eur"] = None                                 # w Symulatorze 0 = brak ceny („do negocjacji”)
    if kind == "pool" and "price_eur" in fields:
        patch.update(price_used_eur=fields["price_eur"], price_kind="oferta", price_note="", price_rule="")
    if kind == "plan" and "price_eur" in fields and float(fields["price_eur"] or 0) != float(row.get("price_eur") or 0):
        patch.update(price_estimated=False, price_note="", price_rule="")      # cena wpisana ręcznie: to już nie szacunek
    if kind in ("pool", "plan"):
        for side in ("start", "end"):
            if f"{side}_country" in fields or f"{side}_postal" in fields:
                lat, lon = coords.get(side, (None, None))
                patch[f"{side}_lat"], patch[f"{side}_lon"] = lat, lon
        if kind == "pool" and any(f in fields for f in LOCATION_FIELDS):
            pts = [patch.get(k, row.get(k)) for k in ("start_lat", "start_lon", "end_lat", "end_lon")]
            patch["distance_est_km"] = round(float(haversine_km(*pts)) * ROAD_FACTOR) if None not in pts else None
    if kind == "pool" and any(f in fields for f in ("price_eur", "distance_km", *LOCATION_FIELDS)):
        patch["profit_single_eur"] = None                         # zysk pojedynczego zlecenia przeliczy kolejne wyszukiwanie
    return patch


def _plan_patch(row: dict, fields: dict, t_per_ldm: float | None, coords: dict) -> dict:
    """Poprawka zlecenia w planie trasy: tylko zmieniane pola, w postaci zapisywanej w planie (daty jako tekst ISO, liczby jako float)."""
    patch = _target_patch("plan", row, fields, t_per_ldm, coords)
    cleaned = ws.clean_order({**row, **patch})
    return {k: cleaned[k] for k in patch if k in cleaned}


def propagate(store: Store, uid: str, fields: dict, *, origin: str, by: str = "", before: dict | None = None, geocode: Geocode | None = None,
              coords: dict | None = None, t_per_ldm: float | None = None, skip_pool: str | None = None, skip_ws: str | None = None,
              skip_variant: int | None = None) -> dict:
    """Wpisuje poprawkę ``fields`` zlecenia ``uid`` do wszystkich jego kopii w bazie (patrz opis modułu). ``origin``: ``sim`` | ``calc`` | ``history``
    (do dziennika). ``skip_pool`` / ``skip_ws`` - format, którego pulę i stan roboczy zmienił już wywołujący; ``skip_variant`` - jego wariant.
    ``coords`` = ``{"start": (lat, lon), "end": (lat, lon)}`` (znane współrzędne); bez nich przy zmianie miejsca użyty zostanie ``geocode``.
    Zwraca liczby zmienionych kopii: ``{"history", "saved", "pool", "workspaces", "plans"}``."""
    fields = clean_fields(fields)
    if not uid:
        return {"history": 0, "saved": 0, "pool": 0, "workspaces": 0, "plans": 0}
    coords = dict(coords or {})
    for side in ("start", "end"):
        if (f"{side}_country" in fields or f"{side}_postal" in fields) and side not in coords:
            row = store.history_row_by_uid(uid) or {}
            c, p = fields.get(f"{side}_country", row.get(f"{side}_country")), fields.get(f"{side}_postal", row.get(f"{side}_postal"))
            coords[side] = tuple(geocode(c, p))[:2] if geocode and c and p else (None, None)
    old = before if before is not None else (store.history_row_by_uid(uid) or {})
    out = {
        "history": store.history_patch(uid, _target_patch("history", old, fields, t_per_ldm, coords), by),
        "saved": store.saved_orders_patch(uid, _target_patch("saved", old, fields, t_per_ldm, coords)),
        "pool": store.pool_patch_uid(uid, lambda r: _target_patch("pool", r, fields, t_per_ldm, coords), skip_owner=skip_pool),
        "workspaces": store.workspaces_patch_uid(uid, lambda r: _target_patch("workspace", r, fields, t_per_ldm, coords), skip_key=skip_ws),
        "plans": store.plans_patch_uid(uid, lambda r: _plan_patch(r, fields, t_per_ldm, coords), by, skip_variant=skip_variant),
    }
    store.log_order_changes(uid, [(k, old.get(k), v) for k, v in fields.items()], by=by, origin=origin)
    return out
