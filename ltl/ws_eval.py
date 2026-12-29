"""Wyliczenia planu (trasa, koszty, harmonogram) wspólne dla interfejsów: API (React) i testy.

Bez zależności od Streamlita. ``ctx`` to dowolny obiekt z polami: ``geocode(kraj, kod) -> (lat, lon)``, ``cost`` (CostParams),
``make_sched(start_at) -> ScheduleParams`` i ``get_route(variant, vias) -> RouteResult``."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from .geo import COUNTRY_CENTROIDS
from . import route_sheet as rsh
from . import workspace as ws
from .optimizer import TimeCtx
from .route_edit import Via, evaluate_route, route_for_variant
from .routing import RouteResult
from .runtime import RouteConfig
from .schedule import order_windows


@dataclass
class Eval:
    v: object
    route: RouteResult
    ev: dict
    sch: object
    frame: pd.DataFrame
    vias: list


def vias_of(plan: dict) -> list[Via]:
    return [Via(id=i + 1, leg=int(v["leg"]), lat=float(v["lat"]), lon=float(v["lon"])) for i, v in enumerate(plan["vias"])]


def at_country_centre(country, lat, lon) -> bool:
    """Geokoder, który nie zna kodu, oddaje środek kraju - taki punkt jest tylko przybliżeniem."""
    c = COUNTRY_CENTROIDS.get(str(country or "").upper(), (50.0, 10.0))
    return lat is not None and lon is not None and abs(lat - c[0]) < 1e-6 and abs(lon - c[1]) < 1e-6


def unlocated_points(points) -> list[dict]:
    """Punkty liczone ze środka kraju: ``points`` = (kraj, kod, lat, lon, opis). Każda para kraj + kod raz."""
    out: dict = {}
    for country, postal, lat, lon, what in points:
        if country and postal and at_country_centre(country, lat, lon):
            out.setdefault((country, postal), {"country": country, "postal": postal, "what": []})["what"].append(what)
    return list(out.values())


def unlocated_text(u: dict) -> str:
    return (f"Nie znaleziono kodu {u['country']} {u['postal']} ({', '.join(u['what'])}) - punkt liczony ze środka kraju, więc kilometry i koszty są przybliżone. "
            "Popraw kod albo wpisz współrzędne.")


def stop_points(stops) -> list[tuple]:
    names = {"L": "załadunek", "U": "rozładunek", "S": "start", "W": "punkt dodatkowy", "R": "powrót"}
    return [(s.country, s.postal, s.lat, s.lon, f"{names.get(s.kind, s.kind)} {s.order_id if s.kind in ('L', 'U') else ''}".strip()) for s in stops]


def plan_points(plan: dict) -> list[tuple]:
    out = [(o[f"{side}_country"], o[f"{side}_postal"], o[f"{side}_lat"], o[f"{side}_lon"], f"{what} {o['id']}")
           for o in plan["orders"] for side, what in (("start", "załadunek"), ("end", "rozładunek"))]
    out += [(s.get("country"), s.get("postal"), s.get("lat"), s.get("lon"), "punkt dodatkowy") for s in plan["stops"] if s.get("kind") == "W"]
    st = plan.get("start")
    if st:
        out.append((st.get("country"), st.get("postal"), st.get("lat"), st.get("lon"), "start"))
    return out


def heal_coordinates(plan: dict, geocode) -> None:
    """Współrzędne zapisane w planie, które leżą poza krajem punktu (np. zapisane przed poprawką geokodowania: punkt na Antarktydzie),
    ustalamy od nowa z kodu pocztowego. Poprawka dotyczy planu w pamięci na czas obliczeń - zapis w bazie zmienia się przy najbliższej edycji."""
    from .postal import plausible

    def bad(country, lat, lon) -> bool:
        # środek kraju też liczymy od nowa: kod mógł zostać uzupełniony (ręczne współrzędne, nowsza baza kodów)
        return bool(country) and (lat is None or lon is None or not plausible(country, lat, lon) or at_country_centre(country, lat, lon))

    for o in plan["orders"]:
        for side in ("start", "end"):
            c, p = o.get(f"{side}_country"), o.get(f"{side}_postal")
            if p and bad(c, o.get(f"{side}_lat"), o.get(f"{side}_lon")):
                o[f"{side}_lat"], o[f"{side}_lon"] = geocode(c, p)
    for s in plan["stops"]:
        if s.get("kind") == "W" and s.get("postal") and bad(s.get("country"), s.get("lat"), s.get("lon")):
            s["lat"], s["lon"] = geocode(s["country"], s["postal"])
    st = plan.get("start")
    if st and st.get("postal") and bad(st.get("country"), st.get("lat"), st.get("lon")):
        st["lat"], st["lon"] = geocode(st["country"], st["postal"])


def evaluate_plan(ctx, plan: dict, vehicle: dict, chain: dict | None = None):
    """(Eval | None, powód braku, lista problemów). ``chain`` = koniec poprzedniej trasy auta (start tej, gdy nie ma własnego).
    Trasy są w pamięci podręcznej, więc ponowne wyznaczanie
    następuje tylko po zmianie punktów. Płatne odcinki z planu (prom/pociąg/…) zwiększają koszty i obniżają zysk."""
    heal_coordinates(plan, ctx.geocode)
    problems = ws.validate(plan, vehicle["max_ldm"], vehicle["max_weight_t"]) if (plan["orders"] or plan["stops"]) else []
    if not plan["orders"] and not plan["stops"]:
        return None, "empty", problems
    start = ws.plan_start(plan, vehicle, ctx.geocode, chain)
    v = ws.to_variant(plan, start, ctx.cost)
    if v is None:
        return None, "few", problems
    start_at = datetime.fromisoformat(plan["start_at"]) if plan.get("start_at") else None
    sched = ctx.make_sched(start_at)
    frame = ws.orders_frame(plan)
    time_ctx = TimeCtx(sched, order_windows(frame, sched))
    vias = vias_of(plan)
    route = ctx.get_route(v, vias)
    ev = evaluate_route(v, route, ctx.cost, time_ctx)
    manual = rsh.paid_total(plan)
    if manual:
        ev["total"] += manual
        ev["profit"] -= manual
        ev["fees"] += manual
    ev["manual_fees"] = manual
    problems = problems + ws.data_warnings(plan) + [unlocated_text(u) for u in unlocated_points(stop_points(v.stops))]      # tylko ostrzeżenia - nie blokują
    return Eval(v, route, ev, ev["schedule"], frame, vias), "", problems


def make_route_fn(rcfg: RouteConfig, cache):
    """Funkcja ``get_route(variant, vias)`` z pamięcią podręczną (klucz zawiera współrzędne wszystkich punktów)."""
    def get_route(v, vias) -> RouteResult:
        sig = ("ws", tuple((x.kind, round(x.lat, 5), round(x.lon, 5)) for x in v.stops),
               tuple((x.leg, round(x.lat, 5), round(x.lon, 5)) for x in vias),
               rcfg.provider, rcfg.truck, rcfg.valhalla_url, rcfg.ors_key, rcfg.opts)
        hit = cache.get(sig)
        # trasa z odcinkami liczonymi linią prostą (serwer tras zawiódł) żyje w pamięci krótko, żeby po powrocie serwera wyliczyć ją od nowa
        if hit and (not hit[1].straight_legs or time.time() - hit[0] < 30):
            return hit[1]
        res = route_for_variant(v, vias, rcfg.truck, rcfg.provider, rcfg.ors_key, rcfg.valhalla_url, rcfg.speed_kmh, rcfg.opts)
        cache[sig] = (time.time(), res)
        return res
    return get_route


def end_point(plan: dict, geocode) -> dict | None:
    """Kraj, kod, miejscowość i współrzędne ostatniego rozładunku planu (współrzędne spoza kraju są liczone od nowa) - start następnej trasy auta."""
    last = rsh.last_order(plan)
    if not last:
        return None
    heal_coordinates(plan, geocode)
    last = rsh.last_order(plan)
    if last.get("end_lat") is None or last.get("end_lon") is None or not last.get("end_country"):
        return None
    return {"country": last["end_country"], "postal": last["end_postal"], "city": last.get("end_city") or "",
            "lat": float(last["end_lat"]), "lon": float(last["end_lon"])}


def calendar_days(e: Eval | None) -> int | None:
    """Dni trasy do arkusza: dni na trasie z ``evaluate_route`` (nie mniej niż dni zapłacone w kosztach)."""
    if e is None:
        return None
    days = e.ev.get("route_days")
    return int(days) if days else None
