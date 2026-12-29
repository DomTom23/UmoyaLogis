"""Usługa Kalkulatora dla API (React): lista tras auta z tabelą w układzie arkusza, edycje z kontrolą wersji, dane mapy.

Bez zależności od Streamlita i FastAPI - tylko ``ltl``. Interfejs HTTP to ``api/app.py``."""
from __future__ import annotations

import copy
import dataclasses
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property
from datetime import date, datetime, timedelta
from typing import Callable

import pandas as pd

from . import cargo
from . import order_db
from . import quality
from . import route_sheet as rsh
from . import runtime
from . import validate
from . import workspace as ws
from .duplicates import date_range, window_gap_days
from .geo import Geocoder
from .offer_text import oversize_reason
from .cargo import over_std_reason
from .routing import LRUCache
from .route_edit import apply_edit
from .schedule import ScheduleParams, from_h
from .variant_detail import step_labels, stop_table
from .settings import DEFAULT_FORMAT, load_global
from . import nbp
from . import archive as arch
from .storage import Locked, PlanConflict, StatusConflict, Store
from . import route_order
from .ws_eval import Eval, calendar_days, end_point, evaluate_plan, make_route_fn, plan_points, stop_points, unlocated_points, unlocated_text

class NeedsForce(Exception):
    """Zakończenie trasy wymaga potwierdzenia: trasy nie udało się dokładnie policzyć (do archiwum trafiłyby przybliżone liczby)."""


_GEOCODERS: dict[bool, Geocoder] = {}
_GEO_LOCK = threading.Lock()
ROUTE_CACHE = LRUCache(600)


def geocoder(online: bool) -> Geocoder:
    with _GEO_LOCK:
        if online not in _GEOCODERS:
            _GEOCODERS[online] = Geocoder(online=online)
        return _GEOCODERS[online]


def jsonable(x):
    """Zamienia wynik obliczeń (numpy, NaN, daty) na typy zapisywalne w JSON."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        try:
            x = x.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


_FX_KEYS = nbp.FX_KEYS + ("s_fxauto",)               # kursy walut nie wpływają na arkusze tras (ceny zleceń w planie są w EUR) - ich zmiana nie unieważnia pamięci arkuszy


@dataclass
class WsCtx:
    """Kontekst obliczeń (spełnia wymagania ``ws_eval.evaluate_plan``) zbudowany z formatu ustawień."""
    fmt: str
    vals: dict
    cost: object
    rcfg: object
    geocode: Callable
    place: Callable
    make_sched: Callable
    get_route: Callable

    @cached_property
    def sig(self) -> tuple:                      # ustawienia kontekstu nie zmieniają się po utworzeniu - podpis liczymy raz
        return (self.fmt, tuple(sorted((k, str(v)) for k, v in self.vals.items() if (k.startswith("s_") and k not in _FX_KEYS) or k == "opt_online")))

    @cached_property
    def cargo(self):
        """Reguły ładunku z ustawień wspólnych: przelicznik t/LDM, próg zaznaczania ciężkich ofert i limity zestawu (``cargo.CargoRules``)."""
        return runtime.cargo_rules(self.vals)


def _place_text(st: dict) -> str:
    """Miejsce przystanku do opisów odcinków: „DE 22867 Hamburg”."""
    return " ".join(x for x in (st.get("country"), st.get("postal"), st.get("city")) if x)


class WorkspaceService:
    def __init__(self, store: Store, valhalla_url: str | None = None):
        self.store = store
        self.valhalla_url = valhalla_url
        self._sheet_cache: dict = {}
        self._end_cache: dict = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ kontekst z formatu ustawień
    def formats(self) -> list[str]:
        return [DEFAULT_FORMAT] + [n for n in self.store.list_formats() if n != DEFAULT_FORMAT]

    def ctx(self, fmt: str | None) -> WsCtx:
        fmt = fmt if fmt in self.formats() else DEFAULT_FORMAT
        vals = runtime.format_values(self.store.get_format(fmt), load_global(self.store))
        cost = runtime.cost_params(vals)
        rcfg = runtime.route_config(vals, self.valhalla_url)
        geo = geocoder(vals["opt_online"])

        def geocode(country, postal):
            geo.prefetch([(country, postal)])
            lat, lon, _src = geo.locate(country, postal)
            geo.save()
            return float(lat), float(lon)

        def place(country, postal):
            name = geo.place_name(country, postal)
            geo.save()
            return name

        return WsCtx(fmt, vals, cost, rcfg, geocode, place,
                     lambda start_at: runtime.schedule_params(vals, cost, start_at), make_route_fn(rcfg, ROUTE_CACHE))

    # ------------------------------------------------------------ pojazdy
    def vehicles(self, active_only: bool = True) -> list[dict]:
        df = self.store.vehicles(active_only=active_only)
        return [jsonable(r) for r in df.to_dict("records")]

    def vehicle(self, vid: int) -> dict | None:
        df = self.store.vehicles(active_only=False)
        df = df[df["id"] == int(vid)]
        return jsonable(df.iloc[0].to_dict()) if len(df) else None

    def plan_problems(self, variant_id: int) -> list[str]:
        """Problemy planu wariantu (przeładowanie naczepy, brak LDM i wagi, zła kolejność punktów) - zwracane po dodaniu zleceń, żeby ostrzec od razu."""
        vrow = self.store.get_variant(variant_id)
        route = self.store.get_route(vrow["route_id"]) if vrow else None
        vehicle = self.vehicle(route["vehicle_id"]) if route else None
        if not vehicle:
            return []
        plan = self._plan(vrow)
        if not (plan["orders"] or plan["stops"]):
            return []
        return (ws.validate(plan, vehicle["max_ldm"], vehicle["max_weight_t"]) + ws.data_warnings(plan)
                + [unlocated_text(u) for u in unlocated_points(plan_points(plan))])

    # ------------------------------------------------------------ arkusz wariantu i auta
    def _plan(self, vrow: dict) -> dict:
        import copy as _c
        return ws.normalize_plan(_c.deepcopy(vrow["data"]))

    def _vehicle_place(self, ctx: WsCtx, vehicle: dict) -> str:
        return rsh.place_label(vehicle.get("start_country", ""), vehicle.get("start_postal", ""),
                               vehicle.get("start_city", ""), ctx.place) if vehicle.get("start_country") else "—"

    def prev_end(self, ctx: WsCtx, vehicle: dict, routes: list[dict], route: dict, selected: dict | None = None) -> dict:
        """Gdzie i kiedy skończyła się poprzednia trasa auta: {"place", "date", "start"}; ``start`` = punkt (kraj, kod, miejscowość, współrzędne),
        z którego jedzie ta trasa, gdy nie ma własnego startu. Bierze najbliższą poprzednią trasę, która ma zlecenia; bez niej - miejsce
        startu pojazdu (``start`` puste: trasa liczy się od bazy)."""
        before = []
        for r in routes:
            if r["id"] == route["id"]:
                break
            before.append(r)
        for r in reversed(before):
            vid = self._shown_variant(r, selected)
            row = self.store.get_variant(vid) if vid else None
            if not row:
                continue
            plan = self._plan(row)
            end = rsh.end_of(plan, ctx.place)
            if end["place"] != "—":
                return {**end, "start": end_point(plan, ctx.geocode), "driver": r.get("driver", "")}
        return {"place": self._vehicle_place(ctx, vehicle), "date": None, "start": None, "driver": ""}

    @staticmethod
    def _shown_variant(route: dict, selected: dict | None) -> int | None:
        """Wariant trasy, który liczy się w jej planie: wybrany (``selected``, tylko trasa robocza) albo aktywny. Trasa w trakcie i zakończona ma jeden wariant."""
        pick = (selected or {}).get(route["id"]) if route.get("status", "draft") == "draft" else None
        return pick or route["active_variant_id"]

    def _chain(self, ctx: WsCtx, vehicle: dict, routes: list[dict] | None, route: dict | None, plan: dict,
               selected: dict | None = None) -> dict | None:
        """Start z końca poprzedniej trasy (do ``evaluate_plan``); None, gdy wariant ma własny start albo wymusza bazę auta albo nie ma poprzedniej trasy."""
        if plan.get("start") or plan.get("start_base") or not routes or not route:
            return None
        return self.prev_end(ctx, vehicle, routes, route, selected)["start"]

    @staticmethod
    def _sheet_key(ctx: WsCtx, vehicle: dict, vrow: dict, prev: dict, driver: str = "") -> tuple:
        """Klucz pamięci arkuszy: wszystko, od czego zależy arkusz poza planem i ustawieniami - poprzednia trasa oraz dane pojazdu (limity naczepy ->
        ostrzeżenia o przeładowaniu, miejsce startu -> km dojazdu); bez tego po edycji auta arkusz zostawał stary do restartu."""
        veh_sig = tuple(vehicle.get(k) for k in ("max_ldm", "max_weight_t", "start_country", "start_postal", "start_city"))
        st = prev.get("start") or {}
        chain_sig = tuple(st.get(k) if k not in ("lat", "lon") or st.get(k) is None else round(st[k], 5) for k in ("country", "postal", "lat", "lon"))
        return (vrow["id"], vrow["version"], ctx.sig, prev["place"], str(prev["date"]), veh_sig, chain_sig, (driver or "").casefold(), (prev.get("driver") or "").casefold())

    def variant_sheet(self, ctx: WsCtx, vehicle: dict, routes: list[dict], route: dict, vrow: dict,
                      prev: dict | None = None, selected: dict | None = None) -> dict:
        if route.get("status") == "done" and vrow["id"] == route["active_variant_id"]:        # zakończona: zamrożona migawka, bez liczenia od nowa
            frozen = self.store.get_archive_snapshot(route["id"])
            if frozen is not None:
                return self.route_fields(dict(frozen[0]), route, self.store.list_variants(route["id"]))
        prev = prev or self.prev_end(ctx, vehicle, routes, route, selected)
        out = dict(self.base_sheet(ctx, vehicle, route, vrow, prev))     # płytka kopia: poniżej nadpisujemy tylko pola najwyższego poziomu, a zagnieżdżone dane są tylko do odczytu
        out["label"] = vrow["label"]                      # nazwę wariantu da się zmienić bez zmiany wersji planu - arkusz z pamięci miałby starą
        return self.route_fields(out, route, self.store.list_variants(route["id"]))

    def base_sheet(self, ctx: WsCtx, vehicle: dict, route: dict, vrow: dict, prev: dict) -> dict:
        """Arkusz wariantu bez pól trasy (z pamięci podręcznej, a gdy go tam nie ma - policzony i zapamiętany)."""
        key = self._sheet_key(ctx, vehicle, vrow, prev, route.get("driver", ""))
        with self._lock:
            hit = self._sheet_cache.get(key)
        if hit is None:
            hit = self._build_sheet(ctx, vehicle, route, vrow, self._plan(vrow), prev)      # plan (głęboka kopia) tylko, gdy arkusza nie ma w pamięci
            if not (hit.get("route_info") or {}).get("straight_legs"):    # linia prosta po awarii serwera tras: arkusza nie zapamiętujemy
                with self._lock:
                    if len(self._sheet_cache) > 400:
                        self._sheet_cache.clear()
                    self._sheet_cache[key] = hit
        return hit

    @staticmethod
    def route_fields(out: dict, route: dict, variants: list[dict]) -> dict:
        """Pola trasy (numer, status, wariant wybrany i lista wariantów) dołożone do arkusza wariantu. Trasa w trakcie i zakończona pokazuje
        tylko wybrany wariant (``variants_hidden`` = ile innych zostało w bazie, schowanych do czasu cofnięcia do roboczych)."""
        out["route_id"], out["code"], out["seq"] = route["id"], route["code"], route["seq"]
        out["driver"] = route.get("driver", "") or ""
        if isinstance(out.get("row"), dict):                  # arkusz bywa z pamięci (wspólny, tylko do odczytu): kierowca trasy to jej własność, nie wariantu
            out["row"] = {**out["row"], "Kierowca": out["driver"] or None}
        out["active_variant_id"] = route["active_variant_id"]
        out["status"] = route.get("status", "draft")
        out["started_at"], out["finished_at"], out["finished_by"] = route.get("started_at"), route.get("finished_at"), route.get("finished_by", "")
        shown = [v for v in variants if out["status"] == "draft" or v["id"] == route["active_variant_id"]]
        out["variants"] = [{"id": v["id"], "label": v["label"], "n_orders": v["n_orders"], "active": v["id"] == route["active_variant_id"]} for v in shown]
        out["variants_hidden"] = len(variants) - len(shown)
        return out

    @staticmethod
    def shared_day_credit(ctx: WsCtx, route: dict, prev: dict, depart, ev: dict | None) -> float:
        """Ulga na wspólny dzień pracy kierowcy: gdy poprzednia trasa tego auta kończy się (ostatni rozładunek) tego samego dnia, w którym ta się zaczyna,
        dniówka kierowcy (``s_day``, np. 300 EUR) jest naliczona raz - ta trasa dostaje ulgę o jedną dniówkę (nie większą niż jej koszt pracy). Dwóch różnych
        kierowców (obaj wybrani na trasach) to dwie dniówki, więc ulgi nie ma; brak wyboru kierowcy = jeden kierowca auta."""
        pdate = prev.get("date")
        if ev is None or not pdate or depart is None or pdate != depart:
            return 0.0
        a, b = (prev.get("driver") or "").strip().casefold(), (route.get("driver") or "").strip().casefold()
        if a and b and a != b:
            return 0.0
        return round(max(0.0, min(float(ctx.cost.day_cost_eur), float(ev.get("labor") or 0.0))), 2)

    def _build_sheet(self, ctx: WsCtx, vehicle: dict, route: dict, vrow: dict, plan: dict, prev: dict) -> dict:
        e: Eval | None
        chain = None if (plan.get("start") or plan.get("start_base")) else prev.get("start")     # start = koniec poprzedniej trasy auta
        e, why, problems = (evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", []))
        error = ""
        if plan["orders"]:
            rsh.warm_places([plan], ctx.place)
        depart = None                                  # data wyjazdu z punktu startowego = początek trasy
        if plan.get("start_at"):
            depart = datetime.fromisoformat(plan["start_at"]).date()
        elif e is not None:
            depart = from_h(e.sch.start_h).date()
        credit = self.shared_day_credit(ctx, route, prev, depart, e.ev if e else None)
        if credit:                                     # poprzednia trasa tego auta kończy się dnia, w którym ta się zaczyna: dniówka kierowcy raz, nie dwa razy
            e = dataclasses.replace(e, ev={**e.ev, "labor": e.ev["labor"] - credit, "total": e.ev["total"] - credit,
                                           "profit": e.ev["profit"] + credit, "shared_day_credit": credit})
        shown_prev = {"place": self._vehicle_place(ctx, vehicle), "date": prev.get("date")} if plan.get("start_base") else prev
        route_row, order_rows, end = rsh.build_sheet(route["code"], plan, e.ev if e else None, e.route.km if e else None,
                                                     calendar_days(e), shown_prev, ctx.place, depart, ctx.cargo.warn_t_per_ldm, ctx.cargo)
        info = None
        by_country: list = []
        cost = None
        sched = None
        crossings = []
        if e is not None:
            r = e.route
            info = {"km": r.km, "hours": r.hours, "provider": r.provider, "real": r.has_real, "error": r.error,
                    "straight_legs": list(r.straight_legs), "notes": r.notes}
            ev = e.ev
            cost = {k: ev.get(k) for k in ("revenue", "total", "profit", "fuel", "tolls", "labor", "fees", "idle_cost", "days",
                                           "drive_h", "loaded_km", "empty_km", "manual_fees", "shared_day_credit")}
            cost["peak_ldm"], cost["peak_weight_t"] = e.v.peak_ldm, e.v.peak_weight_t
            by_country = [{"cc": r["cc"], "km": round(r["km"], 1), "toll": round(r["toll"], 2), "fuel": round(r["fuel"], 2)}
                          for r in ev.get("by_country", []) if r["km"] >= 0.5]      # km, myto i paliwo w krajach trasy (stawki wg kraju albo ogólne)
            cost["orders_total"] = round(sum(r["Koszt razem (€)"] or 0.0 for r in order_rows), 2)       # suma kosztów zleceń (udział wg km); reszta to puste km i dojazd
            s = e.sch
            sched = {"feasible": s.feasible, "max_late_h": s.max_late_h, "wait_h": s.wait_h, "rest_h": s.rest_h,
                     "start": from_h(s.start_h).isoformat(timespec="minutes"), "end": from_h(s.end_h).isoformat(timespec="minutes"),
                     "total_h": s.total_h,
                     "late": [{"order_id": x.order_id, "kind": x.kind, "late_h": x.late_h} for x in s.stops if x.late_h > 1e-9]}
            crossings = [{"kind": c.kind, "name": c.name} for c in ev.get("crossings", [])]
        children = []
        for o, row in zip(plan["orders"], order_rows):
            children.append({"order_id": o["id"], **row})
        v = ctx.vals                                      # stawki, z których policzono koszty - pokazujemy je w podsumowaniu trasy (przejrzystość)
        assumptions = {"fuel_eur_l": v["s_fuel"], "cons_l_100km": v["s_cons"], "toll_eur_km": v["s_toll"], "day_cost_eur": v["s_day"],
                       "speed_kmh": v["s_speed"], "handling_h": v["s_hand"], "channel_eur": v["s_chan"], "tunnel_eur": v["s_tun"], "windows": bool(v["s_win"]),
                       "countries": v.get("s_countries") or []}
        unlocated = [{"country": u["country"], "postal": u["postal"]} for u in unlocated_points(stop_points(e.v.stops))] if e is not None else []
        start_info = None                                 # skąd startuje trasa: własny punkt / koniec poprzedniej trasy / baza auta
        if e is not None:
            s0 = e.v.stops[0] if e.v.stops and e.v.stops[0].kind == "S" else None
            source = "own" if plan.get("start") else ("vehicle" if (plan.get("start_base") or not chain) else "prev")
            start_info = {"source": source, "place": f"{s0.country} {s0.postal} {s0.city}".strip() if s0 else ""}
        estimated = [{"id": o["id"], "price": o["price_eur"], "rule": o.get("price_rule", ""), "note": o.get("price_note", "")}
                     for o in plan["orders"] if o.get("price_estimated") and not o.get("cancelled")]      # ceny szacunkowe (nie z ofert) wliczone w fracht trasy
        return jsonable({
            "variant_id": vrow["id"], "label": vrow["label"], "version": vrow["version"], "updated_by": vrow["updated_by"],
            "updated_at": vrow["updated_at"], "note": plan.get("note", ""), "start_at": plan.get("start_at"),
            "row": route_row, "children": children, "evaluated": e is not None, "why": why, "problems": problems, "unlocated": unlocated,
            "route_info": info, "cost": cost, "by_country": by_country, "schedule": sched, "crossings": crossings,
            "paid_sections": plan.get("paid_sections", []), "end": end, "end_point": end_point(plan, ctx.geocode) if plan["orders"] else None,
            "assumptions": assumptions, "start": start_info, "estimated_orders": estimated,
            "orders": [{k: od.get(k) for k in ("id",) + self.ORDER_DATA_FIELDS} for od in plan["orders"]],
            "limits": {"max_ldm": vehicle["max_ldm"], "max_weight_t": vehicle["max_weight_t"]},
            "over_std": over_std_reason(*ws.peaks(plan), ctx.cargo),         # trasa liczona, ale ładunek większy niż na zwykłą naczepę
        })

    FLEET_WORKERS = 8        # tyle tras auta liczymy naraz (zapytania do serwera tras i tak ogranicza routing._REQUESTS)

    def _end_info(self, ctx: WsCtx, vrow: dict) -> dict | None:
        """Koniec trasy jako start następnej: {"place", "date", "start"} albo None, gdy trasa nie ma zleceń. Liczone z samego planu (bez wyznaczania
        trasy po drogach), więc kolejne trasy auta można liczyć równolegle; wynik pamiętany jak arkusz (id i wersja wariantu + ustawienia)."""
        key = (vrow["id"], vrow["version"], ctx.sig)
        with self._lock:
            hit = self._end_cache.get(key, False)
        if hit is not False:
            return dict(hit) if hit else None
        plan = self._plan(vrow)
        info = None
        if plan["orders"]:
            end = rsh.end_of(plan, ctx.place)
            info = {"place": end["place"], "date": end["date"], "start": end_point(plan, ctx.geocode)}
        with self._lock:
            if len(self._end_cache) > 800:
                self._end_cache.clear()
            self._end_cache[key] = info
        return dict(info) if info else None

    def fleet(self, ctx: WsCtx, vehicle: dict, scope: str, owner: str, selected: dict | None = None) -> list[dict]:
        """Trasy robocze i w trakcie (kolejność jazdy; zakończone: ``done_routes``) - dla każdej wybrany lub aktywny wariant; koniec trasy = początek następnej.
        Start każdej trasy wynika tylko z planów poprzednich (``_end_info``), dlatego arkusze - a z nimi zapytania do serwera tras - liczą się równolegle;
        wynik jest taki sam jak przy liczeniu po kolei."""
        routes = self.store.list_routes(scope, owner, vehicle["id"])
        items = []
        for r in routes:
            if r["status"] == "done":                         # zakończone trasy są zamrożone (``done_routes``) - nie liczymy ich od nowa
                continue
            vid = self._shown_variant(r, selected)
            vrow = self.store.get_variant(vid) if vid else None
            if vrow is not None:
                items.append((r, vrow))
        if not items:
            return []
        cold_ends = sum(1 for _, vrow in items if (vrow["id"], vrow["version"], ctx.sig) not in self._end_cache)
        ends = self.run_parallel([lambda vrow=vrow: self._end_info(ctx, vrow) for _, vrow in items], parallel=cold_ends > 1)
        prevs, prev = [], self.prev_end(ctx, vehicle, routes, items[0][0], selected)
        for (r, _), end in zip(items, ends):
            prevs.append(prev)
            if end:                                           # trasa bez zleceń nie przesuwa startu następnej
                prev = {"place": end["place"], "date": end["date"], "start": end["start"], "driver": r.get("driver", "")}
        cold = sum(1 for (r, vrow), p in zip(items, prevs) if self._sheet_key(ctx, vehicle, vrow, p, r.get("driver", "")) not in self._sheet_cache)
        return self.run_parallel([lambda r=r, vrow=vrow, p=p: self.variant_sheet(ctx, vehicle, routes, r, vrow, prev=p, selected=selected)
                                  for (r, vrow), p in zip(items, prevs)], parallel=cold > 1)

    def run_parallel(self, tasks: list[Callable], parallel: bool = True) -> list:
        """Wykonuje zadania w wątkach i zwraca wyniki w kolejności zadań; bez wątków, gdy zadanie jest jedno albo ``parallel`` = False
        (np. wszystko już w pamięci podręcznej - wątki tylko by spowalniały)."""
        if len(tasks) < 2 or not parallel:
            return [t() for t in tasks]
        with ThreadPoolExecutor(max_workers=min(self.FLEET_WORKERS, len(tasks))) as ex:
            return list(ex.map(lambda t: t(), tasks))

    # ------------------------------------------------------------ pulpit (ekran startowy)
    DUE_SOON_DAYS = 7        # „płatność za chwilę”: termin w tylu dniach

    def dashboard(self, scope: str, owner: str, today: date | None = None) -> dict:
        """Ekran startowy: trasy w trakcie, należności (po terminie i z bliskim terminem) oraz stan aut. Liczy się z samych zapisanych planów - bez
        wyznaczania tras po drogach, więc otwiera się od razu. Płatności dotyczą tras w trakcie i zakończonych (robocze nie są jeszcze wykonane)."""
        today = today or date.today()
        active, vehicles, overdue, soon = [], [], [], []
        open_total = 0.0
        no_term = drafts = 0
        for veh in self.vehicles():
            state = {"id": veh["id"], "name": veh["name"], "busy": False, "last_place": "", "last_date": None, "next_code": "", "next_start": None,
                     "base": " ".join(x for x in (veh.get("start_country"), veh.get("start_postal"), veh.get("start_city")) if x)}
            for r in self.store.list_routes(scope, owner, veh["id"]):
                row = self.store.get_variant(r["active_variant_id"]) if r["active_variant_id"] else None
                if row is None:
                    continue
                plan = self._plan(row)
                orders = {o["id"]: o for o in plan["orders"]}
                first = next((orders.get(s.get("order_id")) for s in plan["stops"] if s["kind"] == "L"), None)
                last = next((orders.get(s.get("order_id")) for s in reversed(plan["stops"]) if s["kind"] == "U"), None)
                loads = [o["load_date"] for o in plan["orders"] if o.get("load_date")]
                ends = [o["unload_date"] for o in plan["orders"] if o.get("unload_date")]
                start = plan["start_at"][:10] if plan.get("start_at") else (min(loads) if loads else None)
                end = max(ends) if ends else None
                origin = rsh.place_label(first["start_country"], first["start_postal"], first["start_city"]) if first else "—"
                target = rsh.place_label(last["end_country"], last["end_postal"], last["end_city"]) if last else "—"
                if r["status"] == "draft":
                    drafts += 1
                    if plan["orders"] and not state["next_code"]:
                        state["next_code"], state["next_start"] = r["code"], start
                    continue
                if r["status"] == "active":
                    state["busy"] = True
                    active.append({"route_id": r["id"], "vehicle_id": veh["id"], "vehicle": veh["name"], "code": r["code"], "driver": r.get("driver", ""),
                                   "from": origin, "to": target, "start": start, "end": end, "n_orders": len(orders),
                                   "revenue": round(sum(ws.order_revenue(o) for o in plan["orders"]), 2), "late": bool(end and end < today.isoformat())})
                if last and (state["last_date"] is None or (end or "") >= state["last_date"]):
                    state["last_place"], state["last_date"] = target, end
                for o in plan["orders"]:
                    amount = ws.order_revenue(o)
                    status = o.get("pay_status") or ws.PAY_STATUSES[0]
                    if amount <= 0 or status == "opłacone":
                        continue
                    open_total += amount
                    due = None
                    if o.get("unload_date") and o.get("pay_term_days"):
                        due = date.fromisoformat(o["unload_date"]) + timedelta(days=int(o["pay_term_days"]))
                    late = status == "przeterminowane" or (due is not None and due < today)
                    item = {"route_id": r["id"], "vehicle_id": veh["id"], "vehicle": veh["name"], "code": r["code"], "order_id": o["id"],
                            "client": o.get("client") or "", "amount": round(amount, 2), "due": due.isoformat() if due else None,
                            "days": (today - due).days if due else None, "route_status": r["status"]}
                    if late:
                        overdue.append(item)
                    elif due is not None and (due - today).days <= self.DUE_SOON_DAYS:
                        soon.append(item)
                    elif due is None:
                        no_term += 1
            vehicles.append(state)
        active.sort(key=lambda x: x["end"] or "9999")
        overdue.sort(key=lambda x: x["due"] or "")
        soon.sort(key=lambda x: x["due"])
        return {"today": today.isoformat(), "active": active, "vehicles": vehicles, "drafts": drafts,
                "payments": {"overdue": overdue, "soon": soon, "overdue_total": round(sum(x["amount"] for x in overdue), 2),
                             "soon_total": round(sum(x["amount"] for x in soon), 2), "open_total": round(open_total, 2), "no_term": no_term}}

    # ------------------------------------------------------------ mapa
    def map_data(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None = None, route: dict | None = None) -> dict:
        plan = self._plan(vrow)
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e, why, _ = evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", [])
        if e is None:
            return {"stops": [], "legs": [], "vias": [], "why": why}
        labels = step_labels(e.v.stops)                      # ta sama numeracja co w „Przebiegu krok po kroku” w Symulatorze: S, 1, 2, 3…
        by_id = e.frame.set_index("id") if len(e.frame) else None
        timing = e.sch.stops if len(e.sch.stops) == len(e.v.stops) else []
        stops, ldm, wt = [], 0.0, 0.0
        for i, s in enumerate(e.v.stops):
            o = by_id.loc[s.order_id] if (by_id is not None and s.kind in ("L", "U") and s.order_id in by_id.index) else None
            if o is not None:
                sign = 1 if s.kind == "L" else -1
                ldm = max(ldm + sign * float(o.get("ldm") or 0), 0.0)
                wt = max(wt + sign * float(o.get("weight_t") or 0), 0.0)
            t = timing[i] if timing else None
            stops.append({"kind": s.kind, "order_id": s.order_id, "lat": s.lat, "lon": s.lon, "country": s.country, "postal": s.postal,
                          "city": s.city, "step": labels[i], "client": (str(o.get("client") or "") if o is not None else ""),
                          "ldm_after": round(ldm, 2), "t_after": round(wt, 2),
                          "arrive": from_h(t.arrive_h).isoformat(timespec="minutes") if t else None,
                          "depart": from_h(t.end_h).isoformat(timespec="minutes") if t else None,
                          "wait_h": round(t.wait_h, 1) if t else 0.0, "rest_h": round(t.rest_h, 1) if t else 0.0,
                          "late_h": round(t.late_h, 1) if t else 0.0})
        legs = [[[float(p[0]), float(p[1])] for p in (leg.shape or [])] for leg in e.route.legs]
        leg_info, cum_km, cum_h = [], 0.0, 0.0
        for i, (a, b, leg) in enumerate(zip(stops, stops[1:], e.route.legs)):
            cum_km += float(leg.km)
            cum_h += float(leg.hours)
            leg_info.append({"leg": i, "from_step": a["step"], "to_step": b["step"], "from": _place_text(a), "to": _place_text(b),
                             "km": round(float(leg.km), 1), "h": round(float(leg.hours), 2), "cum_km": round(cum_km, 1), "cum_h": round(cum_h, 2),
                             "loaded": a["ldm_after"] > 0 or a["t_after"] > 0, "straight": i in e.route.straight_legs,
                             "ldm": a["ldm_after"], "t": a["t_after"], "note": getattr(leg, "note", "") or ""})
        totals = {"km": round(float(e.route.km), 1), "h": round(float(e.route.hours), 2),
                  "loaded_km": round(sum(x["km"] for x in leg_info if x["loaded"]), 1),
                  "empty_km": round(sum(x["km"] for x in leg_info if not x["loaded"]), 1),
                  "peak_ldm": round(e.v.peak_ldm, 2), "peak_t": round(e.v.peak_weight_t, 2),
                  "max_ldm": vehicle["max_ldm"], "max_t": vehicle["max_weight_t"],
                  "start": from_h(e.sch.start_h).isoformat(timespec="minutes"), "end": from_h(e.sch.end_h).isoformat(timespec="minutes"),
                  "wait_h": round(e.sch.wait_h, 1), "rest_h": round(e.sch.rest_h, 1), "over_std": over_std_reason(e.v.peak_ldm, e.v.peak_weight_t, ctx.cargo)}
        return jsonable({"stops": stops, "legs": legs, "leg_info": leg_info, "totals": totals,
                         "crossings": [{"kind": c.kind, "name": c.name} for c in e.ev.get("crossings", [])],
                         "vias": [{"id": v.id, "leg": v.leg, "lat": v.lat, "lon": v.lon} for v in e.vias],
                         "straight_legs": list(e.route.straight_legs), "error": e.route.error, "notes": e.route.notes, "why": ""})

    # ------------------------------------------------------------ edycje z kontrolą wersji
    @staticmethod
    def check_editable(row: dict, payments_only: bool = False) -> None:
        """Blokady wg statusu trasy (``Locked``): zakończona jest zamrożona (zmienia się w niej tylko płatności - ``payments_only``), a w trasie w trakcie
        edytuje się wyłącznie wybrany wariant (pozostałe są schowane)."""
        status = row.get("route_status", "draft")
        if status == "done" and not payments_only:
            raise Locked("Trasa jest zakończona - zmienisz w niej tylko płatności, dyspozytora i uwagi. Aby zmienić resztę, wznów trasę.")
        if status != "draft" and row["id"] != row.get("route_active"):
            raise Locked("Trasa w trakcie i zakończona ma jeden, wybrany wariant - ten wariant jest schowany (cofnij trasę do roboczych, aby go zmienić).")

    def require_status(self, route_id: int, *allowed: str, what: str = "Ta zmiana") -> dict:
        """Trasa o jednym z dozwolonych statusów albo ``Locked`` (``StatusConflict(None)``, gdy trasy nie ma)."""
        route = self.store.get_route(route_id)
        if route is None:
            raise StatusConflict(None)
        if route["status"] not in allowed:
            names = {"draft": "roboczej", "active": "w trakcie", "done": "zakończonej"}
            raise Locked(f"{what} jest możliwa tylko w trasie {' lub '.join(names[a] for a in allowed)} (ta trasa jest {self.status_name(route['status'])}).")
        return route

    @staticmethod
    def status_name(status: str) -> str:
        return {"draft": "robocza", "active": "w trakcie", "done": "zakończona"}.get(status, status)

    def edit_variant(self, variant_id: int, version: int, mutate: Callable[[dict], None], user: str, payments_only: bool = False) -> int:
        """Wczytuje wariant, stosuje zmianę i zapisuje z kontrolą wersji. Zwraca nową wersję; PlanConflict przy konflikcie, Locked przy zmianie
        niedozwolonej w statusie trasy (``payments_only`` = zmiana tylko pól, które wolno poprawiać także po zakończeniu trasy)."""
        row = self.store.get_variant(variant_id)
        if row is None:
            raise PlanConflict(None)
        if row["version"] != version:
            raise PlanConflict(row)
        self.check_editable(row, payments_only)
        plan = self._plan(row)
        mutate(plan)
        new_version = self.store.save_variant(variant_id, plan, version, user)
        if row["route_status"] == "done":
            self._sync_done(row["route_id"], plan, new_version, user)
        return new_version

    def _sync_done(self, route_id: int, plan: dict, version: int, user: str) -> None:
        """Po poprawce płatności w zakończonej trasie: ta sama zmiana w zamrożonej migawce i w archiwum (liczby trasy zostają)."""
        frozen = self.store.get_archive_snapshot(route_id)
        if frozen is None:
            return
        at = datetime.now().isoformat(timespec="seconds")
        sheet = arch.patch_payments(frozen[0], plan, version, user, at)
        self.store.update_archive(route_id, sheet, plan, arch.build_orders(sheet, plan))

    # ------------------------------------------------------------ status trasy: robocza -> w trakcie -> zakończona (i z powrotem)
    def start_route(self, route_id: int, user: str, variant_id: int | None = None) -> dict:
        """„Rozpocznij trasę”: robocza -> w trakcie. Wybrany wariant (``variant_id`` albo dotychczas aktywny) zostaje jedynym widocznym, edytowalnym;
        pozostałe chowają się do czasu cofnięcia trasy do roboczych."""
        route = self.require_status(route_id, "draft", what="Rozpoczęcie trasy")
        vid = variant_id or route["active_variant_id"]
        vrow = self.store.get_variant(vid) if vid else None
        if vrow is None or vrow["route_id"] != route_id:
            raise ValueError("Wybierz wariant tej trasy.")
        if not vrow["data"].get("orders"):
            raise ValueError("Wybrany wariant nie ma zleceń - nie da się rozpocząć pustej trasy.")
        return self.store.set_route_status(route_id, "active", ("draft",), user, variant_id=vrow["id"])

    def reopen_route(self, route_id: int, user: str, to: str = "draft") -> dict:
        """Cofnięcie statusu: w trakcie -> robocza albo zakończona -> robocza / w trakcie. Zakończona trasa wypada z archiwum (wróci do niego po
        ponownym zakończeniu, z nowo policzonymi liczbami)."""
        if to not in ("draft", "active"):
            raise ValueError("Można wrócić do statusu: robocza albo w trakcie.")
        self.store.get_route(route_id) or self._gone()
        return self.store.set_route_status(route_id, to, ("done", "active") if to == "draft" else ("done",), user)

    @staticmethod
    def _gone():
        raise StatusConflict(None)

    def finish_route(self, ctx: WsCtx, route_id: int, user: str, variant_id: int | None = None, force: bool = False) -> dict:
        """„Zakończ trasę”: robocza / w trakcie -> zakończona. Arkusz wariantu końcowego liczy się ostatni raz (z bieżącymi stawkami) i zamraża razem z planem
        w archiwum - dalsze zmiany stawek nie ruszają historii, a lista „Zakończone” nie liczy tras od nowa. Gdy trasy nie dało się wyznaczyć po drogach
        (odcinki liczone linią prostą albo brak kompletnych danych), zakończenie wymaga ``force`` - inaczej do archiwum trafiłyby przybliżone liczby."""
        route = self.store.get_route(route_id) or self._gone()
        if route["status"] == "done":
            raise StatusConflict("done")
        vehicle = self.vehicle(route["vehicle_id"])
        vid = variant_id or route["active_variant_id"]
        vrow = self.store.get_variant(vid) if vid else None
        if vehicle is None or vrow is None or vrow["route_id"] != route_id:
            raise ValueError("Wybierz wariant tej trasy.")
        plan = self._plan(vrow)
        if not plan["orders"]:
            raise ValueError("Wybrany wariant nie ma zleceń - nie da się zakończyć pustej trasy.")
        # start liczymy tak, jak będzie w historii: po poprzednio zakończonych trasach auta (zakończona trasa ląduje na końcu zakończonych)
        done = [r for r in self.store.list_routes(route["scope"], route["owner"], route["vehicle_id"], status="done") if r["id"] != route_id]
        chain = done + [route]
        sheet = self.base_sheet(ctx, vehicle, route, vrow, self.prev_end(ctx, vehicle, chain, route))
        info = sheet.get("route_info") or {}
        if not force and (not sheet.get("evaluated") or not info.get("real") or info.get("straight_legs")):
            raise NeedsForce("Trasy nie udało się wyznaczyć po drogach" + (
                f" (odcinki {', '.join(str(i + 1) for i in info['straight_legs'])} liczone linią prostą" + (f": {info['error']}" if info.get("error") else "") + ")"
                if info.get("straight_legs") else " (brak kompletnych danych do policzenia kosztów)" if not sheet.get("evaluated") else "") +
                ". Do archiwum trafiłyby przybliżone liczby - spróbuj ponownie później albo zakończ mimo to.")
        now = datetime.now().isoformat(timespec="seconds")
        record = arch.build_record(route, vehicle, sheet, plan, ctx.fmt, len(self.store.list_variants(route_id)), now, user)
        return self.store.finish_route(route_id, vrow["id"], user, ("draft", "active"), record, arch.build_orders(sheet, plan), sheet, plan,
                                       self._with_fx(sheet.get("assumptions"), ctx), expected_version=vrow["version"], countries=arch.build_countries(sheet))

    def _with_fx(self, assumptions: dict | None, ctx: WsCtx) -> dict:
        """Założenia zakończonej trasy z kursami walut z chwili zatwierdzenia (informacyjnie: liczby trasy są zamrożone w migawce, a ceny zleceń są w EUR od dodania do trasy)."""
        v = ctx.vals
        return {**(assumptions or {}), "pln_per_eur": v["s_pln"], "eur_per_gbp": v["s_gbp"], "eur_per_chf": v["s_chf"], "fx_source": nbp.source_label(self.store)}

    def done_routes(self, ctx: WsCtx, vehicle: dict, scope: str, owner: str) -> list[dict]:
        """Zakończone trasy auta, najnowsza pierwsza - z zamrożonych migawek archiwum (bez liczenia tras po drogach). Zakończona trasa bez migawki
        (np. po ręcznej poprawce bazy) jest liczona na bieżąco."""
        routes = self.store.list_routes(scope, owner, vehicle["id"])
        done = [r for r in routes if r["status"] == "done"]
        if not done:
            return []
        frozen = self.store.done_sheets(scope, owner, vehicle["id"])
        out = []
        for r in done:
            sheet = frozen.get(r["id"])
            if sheet is not None:
                out.append(self.route_fields(dict(sheet), r, self.store.list_variants(r["id"])))
                continue
            vrow = self.store.get_variant(r["active_variant_id"]) if r["active_variant_id"] else None
            if vrow is not None:
                out.append(self.variant_sheet(ctx, vehicle, routes, r, vrow))
        out.sort(key=lambda x: (x.get("finished_at") or "", x["route_id"]), reverse=True)
        return out

    def rename_variant(self, variant_id: int, label: str) -> str:
        """Nowa nazwa wariantu (zmiana nie podnosi wersji planu). Zakończona trasa jest zamrożona, a w trasie w trakcie nazwę ma tylko wybrany wariant."""
        row = self.store.get_variant(variant_id)
        if row is None:
            raise PlanConflict(None)
        self.check_editable(row)
        label = " ".join(str(label or "").split())[:60]
        if not label:
            raise ValueError("Podaj nazwę wariantu.")
        self.store.rename_variant(variant_id, label)
        return label

    def activate_variant(self, route_id: int, variant_id: int) -> None:
        """Wariant wybrany (⭐) trasy roboczej - to jego plan liczy się dla trasy, a po rozpoczęciu trasy zostaje jedynym widocznym."""
        self.require_status(route_id, "draft", what="Wybór wariantu")
        row = self.store.get_variant(variant_id)
        if row is None or row["route_id"] != route_id:
            raise ValueError("Ten wariant nie należy do trasy.")
        self.store.set_active_variant(route_id, variant_id)

    def add_variant(self, route_id: int, copy_from: int | None, label: str, user: str) -> int:
        """Nowy wariant trasy roboczej: pusty albo kopia wariantu ``copy_from`` (tej samej trasy)."""
        self.require_status(route_id, "draft", what="Dodanie wariantu")
        data = None
        if copy_from:
            src = self.store.get_variant(copy_from)
            if src is None or src["route_id"] != route_id:
                raise ValueError("Nie ma wariantu do skopiowania.")
            data = src["data"]
        return self.store.add_variant(route_id, data, label=label, by=user or "—")

    def delete_variant(self, variant_id: int) -> bool:
        row = self.store.get_variant(variant_id)
        if row is None:
            return False
        self.require_status(row["route_id"], "draft", what="Usunięcie wariantu")
        return self.store.delete_variant(variant_id)

    def delete_route(self, route_id: int) -> None:
        """Usuwa trasę robocza albo w trakcie; zakończonej nie usuwamy (to historia i archiwum) - najpierw trzeba ją wznowić."""
        self.require_status(route_id, "draft", "active", what="Usunięcie trasy")
        self.store.delete_route(route_id)

    def move_order(self, from_variant: int, to_variant: int, order_id: str, from_version: int, to_version: int, user: str,
                   at: dict | None = None) -> tuple[int, int, dict]:
        """Przenosi zlecenie z jednego wariantu do drugiego atomowo (oba zapisy albo żaden). Zwraca nowe wersje (źródło, cel).
        ``at`` = ``{"order": i, "stop": j}``: miejsce w zleceniach i w kolejności punktów celu (bez niego zlecenie ląduje na końcu). Zwraca też
        dawne miejsce zlecenia w źródle (``at``), więc „Cofnij” może je przywrócić dokładnie tam, gdzie było.
        Błędy: ``PlanConflict`` (ktoś zmienił któryś wariant), ``ValueError`` (brak zlecenia albo ono już jest w celu)."""
        if from_variant == to_variant:
            raise ValueError("Zlecenie jest już na tej trasie.")
        a, b = self.store.get_variant(from_variant), self.store.get_variant(to_variant)
        if a is None or b is None:
            raise PlanConflict(None)
        for row, ver in ((a, from_version), (b, to_version)):
            if row["version"] != ver:
                raise PlanConflict(row)
            self.check_editable(row)                              # zakończonej trasy nie ruszamy, a w trasie w trakcie tylko wybrany wariant
        src, dst = self._plan(a), self._plan(b)
        order = next((o for o in src["orders"] if o["id"] == order_id), None)
        if order is None:
            raise ValueError("Tego zlecenia nie ma na trasie źródłowej.")
        if order_id in ws.order_ids(dst):
            raise ValueError("Zlecenie o tym numerze już jest na trasie docelowej.")
        was = {"order": src["orders"].index(order), "stop": next((i for i, s in enumerate(src["stops"]) if s.get("order_id") == order_id), len(src["stops"]))}
        ws.add_orders(dst, [dict(order)])
        if at is not None:                                       # wstaw na wskazane miejsce zamiast na końcu
            moved = dst["orders"].pop()
            dst["orders"].insert(max(0, min(int(at.get("order", len(dst["orders"]))), len(dst["orders"]))), moved)
            pair, dst["stops"] = dst["stops"][-2:], dst["stops"][:-2]
            j = max(0, min(int(at.get("stop", len(dst["stops"]))), len(dst["stops"])))
            dst["stops"][j:j] = pair
        ws.remove_order(src, order_id)
        va, vb = self.store.save_variants([(from_variant, src, from_version), (to_variant, dst, to_version)], user)
        return va, vb, was

    ORDER_EDIT_FIELDS = {"client": str, "price_eur": float, "extra_pay_eur": float, "dispatcher": str, "pay_status": str,
                         "pay_term_days": int, "cancelled": bool, "note": str}

    def edit_orders(self, variant_id: int, version: int, edits: list[dict], user: str) -> int:
        return self.edit_orders_synced(variant_id, version, edits, user)[0]

    def edit_orders_synced(self, variant_id: int, version: int, edits: list[dict], user: str, ctx: WsCtx | None = None) -> tuple[int, dict]:
        """Edycja pól zleceń (zleceniodawca, cena, dyspozytor, płatności…) z kontrolą wersji. Zwraca (nowa wersja, ``{"pool": bool, "workspace": bool}``):
        zmiany wspólnych pól zapisują się też na liście zleceń (patrz ``sync_order_lists``)."""
        changes: list[tuple[dict, dict]] = []
        edits = [validate.order_values(ed) for ed in edits]                     # ujemne, nieczytelne itp. = błąd zanim cokolwiek się zapisze
        row = self.store.get_variant(variant_id)
        done = row is not None and row["route_status"] == "done"
        if done and any(k != "order_id" and k not in arch.DONE_EDITABLE for ed in edits for k in ed):
            raise Locked("Trasa jest zakończona - zmienisz w niej tylko płatności, dyspozytora i uwagę zlecenia. Aby zmienić resztę, wznów trasę.")

        def mutate(plan: dict) -> None:
            by_id = {o["id"]: o for o in plan["orders"]}
            before = {i: dict(by_id[i]) for i in {ed.get("order_id") for ed in edits} if i in by_id}
            for ed in edits:
                o = by_id.get(ed.get("order_id"))
                if o is None:
                    continue
                for k, v in ed.items():
                    if k in self.ORDER_EDIT_FIELDS:
                        if k == "price_eur" and o.get("price_estimated") and float(v or 0) != float(o.get("price_eur") or 0):
                            o["price_estimated"], o["price_note"], o["price_rule"] = False, "", ""     # cena wpisana ręcznie: to już nie szacunek
                        o[k] = v
            plan["orders"] = [ws.clean_order(o) for o in plan["orders"]]
            after = {o["id"]: o for o in plan["orders"]}
            changes.extend((before[i], after[i]) for i in before if i in after)
        v = self.edit_variant(variant_id, version, mutate, user, payments_only=done)
        return v, self._sync_changes(ctx, changes, user, variant_id)

    # Pola zlecenia, które są też na liście zleceń (pula „Zlecenia z wyszukiwania” i wczytane oferty Symulatora): edycja ich w Kalkulatorze zapisuje się
    # na stałe także tam. Płatności, dyspozytor, dodatkowe wynagrodzenie, anulowanie i uwaga są tylko w Kalkulatorze.
    LIST_FIELDS = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
                   "load_date", "unload_date", "ldm", "weight_t", "price_eur", "distance_km")

    def _sync_changes(self, ctx: WsCtx | None, changes: list[tuple[dict, dict]], by: str = "", variant_id: int | None = None) -> dict:
        out = {"pool": False, "workspace": False}
        db = 0
        for before, after in changes:
            got = self.sync_order_lists(ctx, before, after, by=by, variant_id=variant_id)
            out = {k: out[k] or got.get(k, False) for k in out}
            db += got.get("db", 0)
        return {**out, "db": db} if db else out                      # "db" = ile kopii zlecenia poprawiono w innych miejscach bazy (tylko gdy coś poprawiono)

    def sync_order_lists(self, ctx: WsCtx | None, before: dict, after: dict, fmt: str | None = None, by: str = "", variant_id: int | None = None) -> dict:
        """Przenosi zmiany wspólnych pól zlecenia (``LIST_FIELDS``) na listę zleceń, z której ono pochodzi: do puli i do stanu roboczego Symulatora.
        Lista = format ustawień zapisany w zleceniu (``pool_fmt``), a dla starszych zleceń bieżący format. Wiersz musi mieć ten sam numer i te same
        kody (sprzed zmiany) - numery zleceń powtarzają się między wczytaniami ofert, więc inne zlecenie o tym numerze zostaje nietknięte.
        Zwraca ``{"pool": bool, "workspace": bool}`` (co zaktualizowano)."""
        changed = [f for f in self.LIST_FIELDS if before.get(f) != after.get(f)]
        list_fmt = after.get("pool_fmt") or before.get("pool_fmt") or fmt or (ctx.fmt if ctx else "")
        if not changed:
            return {"pool": False, "workspace": False}
        db = self._propagate_to_db(ctx, before, after, changed, list_fmt, by, variant_id)       # pozostałe kopie zlecenia (historia, tabele, plany, inne formaty)
        extra = {"db": db} if db else {}
        if not list_fmt:
            return {"pool": False, "workspace": False, **extra}

        def common(row: dict) -> dict:
            patch = {f: after[f] for f in changed}
            for f in ("start_country", "end_country"):
                if f in patch:
                    patch[f] = str(patch[f] or "").upper()
            if "load_date" in changed:                              # zmiana daty unieważnia okno godzinowe z oferty (tak samo jak w trasie)
                patch["load_from"] = patch["load_to"] = None
            if "unload_date" in changed:
                patch["unload_from"] = patch["unload_to"] = None
            return patch

        def ws_patch(row: dict) -> dict:
            patch = common(row)
            for f in ("price_eur", "distance_km"):                  # 0 = brak wartości (w Symulatorze: „do negocjacji” / dystans szacowany)
                if f in patch and not patch[f]:
                    patch[f] = None
            return patch

        def pool_patch(row: dict) -> dict:
            from .costs import profit
            from .geo import ROAD_FACTOR, haversine_km
            patch = common(row)
            if "price_eur" in changed:                              # cena wpisana w trasie to już cena „z oferty”, a nie szacunek
                patch.update(price_used_eur=after["price_eur"], price_kind="oferta", price_note="", price_rule="")
            if "weight_t" in changed or "ldm" in changed:           # waga i LDM poprawione ręcznie: ostrzeżenie o zamianie z analizy przestaje być aktualne
                patch["swapped"] = False
            for side in ("start", "end"):
                if f"{side}_country" in changed or f"{side}_postal" in changed:
                    patch[f"{side}_lat"], patch[f"{side}_lon"] = after.get(f"{side}_lat"), after.get(f"{side}_lon")
            if any(f in changed for f in ("start_country", "start_postal", "end_country", "end_postal")):
                pts = [after.get(k) for k in ("start_lat", "start_lon", "end_lat", "end_lon")]
                if None not in pts:                                 # odległość szacunkowa z nowych współrzędnych (jak w analizie)
                    patch["distance_est_km"] = round(float(haversine_km(*pts)) * ROAD_FACTOR)
            if ctx is not None and any(f in changed for f in ("price_eur", "distance_km", "start_country", "start_postal", "end_country", "end_postal")):
                price = patch.get("price_used_eur", row.get("price_used_eur"))
                dist = after.get("distance_km") or patch.get("distance_est_km", row.get("distance_est_km"))
                patch["profit_single_eur"] = round(profit(float(price), float(dist), 2, ctx.cost)["profit"], 0) if price and dist else None
            return patch
        return {"pool": self.store.patch_pool_order(list_fmt, after["id"], before, pool_patch),
                "workspace": self.store.patch_sim_workspace_order(list_fmt, after["id"], before, ws_patch), **extra}

    def _propagate_to_db(self, ctx: WsCtx | None, before: dict, after: dict, changed: list[str], list_fmt: str, by: str, variant_id: int | None) -> int:
        """Jedna baza zleceń: poprawka z Kalkulatora trafia po ``uid`` także do historii ofert, zapisanych tabel, pul i stanów roboczych innych formatów oraz
        do tego samego zlecenia w innych planach tras roboczych i w trakcie (``ltl.order_db``). Zlecenia bez ``uid`` (starsze, wpisane ręcznie) zostają
        poprawiane tylko starym sposobem (numer + kody)."""
        uid = after.get("uid") or before.get("uid")
        if not uid:
            return 0
        coords = {side: (after.get(f"{side}_lat"), after.get(f"{side}_lon")) for side in ("start", "end")
                  if f"{side}_country" in changed or f"{side}_postal" in changed}
        res = order_db.propagate(self.store, uid, {f: after[f] for f in changed}, origin="calc", by=by, before=before, coords=coords,
                                 t_per_ldm=ctx.cargo.t_per_ldm if ctx else None, skip_pool=list_fmt or None, skip_ws=list_fmt or None,
                                 skip_variant=variant_id)
        return sum(res.values())

    def edit_order_db(self, ctx: WsCtx, uid: str, fields: dict, origin: str, by: str = "") -> dict:
        """Jedna baza zleceń (``ltl.order_db``): poprawka zlecenia ``uid`` wchodzi do historii ofert, zapisanych tabel, pul, stanów roboczych i planów tras.
        ``origin`` = ``sim`` (tabele Symulatora: ich własny stan roboczy i pula zmieniają się po stronie przeglądarki / analizy, więc je pomijamy) |
        ``history`` (historia ofert: nic nie pomijamy). Zwraca liczby zmienionych kopii."""
        if origin not in ("sim", "history", "calc"):
            raise ValueError("Nieznane źródło poprawki.")
        skip = ctx.fmt if origin == "sim" else None
        res = order_db.propagate(self.store, uid, fields, origin=origin, by=by, geocode=ctx.geocode, t_per_ldm=ctx.cargo.t_per_ldm,
                                 skip_pool=skip, skip_ws=skip)
        return {"updated": res, "total": sum(res.values())}

    POOL_EDIT_FIELDS = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
                        "load_date", "unload_date", "ldm", "weight_t", "price_eur", "distance_km")

    def edit_pool_order(self, ctx: WsCtx, order_id: str, expect: dict, fields: dict, by: str = "") -> dict:
        """Poprawia zlecenie bezpośrednio w tabeli „Zlecenia z wyszukiwania” (pula): zleceniodawca, miejsca, daty, LDM, waga, cena, dystans. Zmiana zapisuje się
        w puli i - tak jak edycja w trasie - na stałe we wczytanych ofertach Symulatora (``sync_order_lists``), więc przetrwa kolejne wyszukiwanie. ``expect`` = kraje
        i kody zlecenia sprzed zmiany (numery zleceń powtarzają się między wczytaniami ofert). Waga większa niż wynika z LDM podnosi LDM (1 LDM = 1,75 t) -
        ``ldm_recalc`` w odpowiedzi mówi, co przeliczono. Zwraca ``{"order": wiersz puli po zmianie, "lists": {...}, "ldm_recalc"?}``."""
        rows, _ = self.store.get_pool(ctx.fmt)
        before = next((r for r in rows if r.get("id") == order_id and Store._codes(r) == Store._codes(expect)), None)
        if before is None:
            raise ValueError("Tego zlecenia nie ma już na liście (wyszukiwanie zostało powtórzone) - odśwież listę.")
        clean = {k: v for k, v in (fields or {}).items() if k in self.POOL_EDIT_FIELDS}
        if not clean:
            raise ValueError("Brak pól do zmiany.")
        clean = validate.order_values(clean)
        after = dict(before)
        for k, v in clean.items():
            if k in ("client", "start_city", "end_city", "start_postal", "end_postal", "start_country", "end_country"):
                after[k] = str(v or "").strip()
                if k.endswith("country"):
                    after[k] = after[k].upper()
            elif k in ("load_date", "unload_date"):
                after[k] = ws._iso(v)
            else:
                after[k] = ws._num(v)
        for k in ("ldm", "weight_t"):
            if k in clean and not (after[k] and after[k] > 0):
                raise ValueError("LDM i waga muszą być większe od zera.")
        for k in ("price_eur", "distance_km"):
            if k in clean and after[k] is not None and after[k] < 0:
                raise ValueError("Cena i dystans nie mogą być ujemne.")
        for side in ("start", "end"):
            if f"{side}_country" in clean or f"{side}_postal" in clean:
                c, pc = after[f"{side}_country"], after[f"{side}_postal"]
                if len(c) != 2 or not c.isalpha() or not pc:
                    raise ValueError("Podaj dwuliterowy kod kraju i kod pocztowy.")
                after[f"{side}_lat"], after[f"{side}_lon"] = ctx.geocode(c, pc)          # nowe współrzędne (odległość szacunkowa i zysk liczą się od nowa)
        result: dict = {}
        if ("ldm" in clean or "weight_t" in clean) and ctx.cargo.t_per_ldm:                  # 1 LDM = 1,75 t: waga większa niż wynika z LDM podnosi LDM
            fixed = cargo.effective_ldm(after["ldm"], after["weight_t"], ctx.cargo.t_per_ldm)
            if fixed is not None and abs(fixed - float(after["ldm"] or 0.0)) > 1e-9:
                result["ldm_recalc"] = {"from": after["ldm"], "to": fixed, "weight_t": after["weight_t"], "t_per_ldm": ctx.cargo.t_per_ldm}
                after["ldm"] = fixed
        lists = self.sync_order_lists(ctx, before, after, ctx.fmt, by=by)
        fresh = next((r for r in self.store.get_pool(ctx.fmt)[0] if r.get("id") == order_id and Store._codes(r) == Store._codes(after)), None)
        if fresh is None:
            raise ValueError("Nie udało się zapisać zmiany - lista zleceń zmieniła się w międzyczasie. Odśwież listę.")
        fresh["heavy"] = cargo.is_heavy(fresh.get("weight_t"), fresh.get("ldm"), ctx.cargo.warn_t_per_ldm, fresh.get("load_type", ""))
        fresh["t_per_ldm"] = cargo.t_per_ldm_of(fresh.get("weight_t"), fresh.get("ldm"))
        quality.annotate_row(fresh, ctx.cargo)
        return {"order": fresh, "lists": lists, **result}

    def set_paid_sections(self, variant_id: int, version: int, sections: list[dict], user: str) -> int:
        for s in sections:
            validate.number(s.get("cost_eur"), "Koszt płatnego odcinka", validate.MAX_EUR)
        clean = rsh.clean_paid_sections(sections)
        return self.edit_variant(variant_id, version, lambda p: p.__setitem__("paid_sections", clean), user)

    def set_settings(self, variant_id: int, version: int, label: str | None, note: str | None, start_at: str | None,
                     user: str) -> int:
        start_at = validate.stamp(start_at, "Data wyjazdu")

        def mutate(plan: dict) -> None:
            if note is not None:
                plan["note"] = note
            plan["start_at"] = start_at or None
        v = self.edit_variant(variant_id, version, mutate, user)
        if label:
            self.store.rename_variant(variant_id, label)
        return v

    # ------------------------------------------------------------ kolejność punktów, punkty dodatkowe, punkty pośrednie
    @staticmethod
    def _stop_place(plan: dict, s: dict) -> str:
        if s["kind"] == "W":
            return f"{s['country']} {s['postal']} {s['city']}".strip()
        o = next((x for x in plan["orders"] if x["id"] == s["order_id"]), None)
        if not o:
            return "?"
        side = "start" if s["kind"] == "L" else "end"
        return f"{o[f'{side}_country']} {o[f'{side}_postal']} {o[f'{side}_city']}".strip()

    def recalc(self) -> None:
        """Wymusza ponowne wyznaczenie tras po drogach: czyści pamięć podręczną tras i arkuszy (np. po chwilowej awarii serwera tras)."""
        from . import routing
        ROUTE_CACHE.clear()
        routing._LEG_CACHE.clear()
        with self._lock:
            self._sheet_cache.clear()
            self._end_cache.clear()

    def set_start(self, ctx: WsCtx, variant_id: int, version: int, start: dict | None, start_at: str | None, user: str,
                  base: bool = False) -> int:
        """Punkt startowy trasy i data wyjazdu z niego. ``start`` = {country, postal, city} albo None (start automatyczny: koniec poprzedniej
        trasy auta, a bez niej miejsce startu pojazdu); ``base`` = wymuś start z bazy (miejsca startu pojazdu) mimo poprzedniej trasy;
        ``start_at`` = data i godzina wyjazdu (puste = automatycznie, tak by zdążyć na pierwszy załadunek)."""
        new = self.start_point(ctx, start) if (start and not base) else None
        start_at = validate.stamp(start_at, "Data wyjazdu")                # zła data = ValueError (400)

        def mutate(plan: dict) -> None:
            ws.apply_start(plan, new, base, start_at)
        return self.edit_variant(variant_id, version, mutate, user)

    @staticmethod
    def start_point(ctx: WsCtx, start: dict) -> dict:
        """Własny punkt startowy planu z kraju, kodu i miejscowości (współrzędne z kodu pocztowego); ValueError przy błędnym kraju lub kodzie."""
        country = validate.country(start.get("country"), "Kraj punktu startowego")
        postal = validate.postal(start.get("postal"), "Kod punktu startowego")
        if not country or not postal:
            raise ValueError("Podaj dwuliterowy kod kraju i kod pocztowy punktu startowego.")
        lat, lon = ctx.geocode(country, postal)
        return {"country": country, "postal": postal, "city": str(start.get("city", "")).strip(), "lat": lat, "lon": lon}

    def stops_data(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None = None, route: dict | None = None) -> dict:
        """Punkty trasy w kolejności planu (z harmonogramem, gdy trasę da się policzyć) - do widoku „Kolejność punktów”."""
        plan = self._plan(vrow)
        prev = self.prev_end(ctx, vehicle, routes, route)["start"] if routes and route else None      # koniec poprzedniej trasy auta
        chain = None if (plan.get("start") or plan.get("start_base")) else prev
        e, why, problems = evaluate_plan(ctx, plan, vehicle, chain) if (plan["orders"] or plan["stops"]) else (None, "empty", [])
        table = None
        if e is not None:
            try:
                table = stop_table(e.v, e.route, e.frame, e.sch)
            except Exception:                                        # tabela przebiegu jest dodatkiem - nie blokuje edycji kolejności
                table = None
        offset = (len(table) - len(plan["stops"])) if table is not None else 0
        rows = []
        for i, st_ in enumerate(plan["stops"]):
            o = next((x for x in plan["orders"] if x["id"] == st_.get("order_id")), None) if st_["kind"] != "W" else None
            info = {}
            if table is not None and 0 <= i + offset < len(table):
                info = {k: v for k, v in table.iloc[i + offset].to_dict().items() if k not in ("Krok", "Operacja", "Zlecenie", "Miejsce")}
            rows.append({"index": i, "kind": st_["kind"], "order_id": st_["order_id"], "place": self._stop_place(plan, st_),
                         "note": st_.get("note", ""), "client": (o or {}).get("client", ""),
                         "date": (o or {}).get("load_date" if st_["kind"] == "L" else "unload_date"), "info": info})
        s0 = e.v.stops[0] if e is not None and e.v.stops and e.v.stops[0].kind == "S" else None
        custom = plan.get("start")
        source = "own" if custom else ("vehicle" if (plan.get("start_base") or not prev) else "prev")     # skąd bierze się start trasy
        start = {"custom": bool(custom), "source": source, "base": bool(plan.get("start_base")), "start_at": plan.get("start_at"),
                 "auto_depart": from_h(e.sch.start_h).isoformat(timespec="minutes") if e is not None else None,
                 "country": (s0.country if s0 else (custom or {}).get("country", "")), "postal": s0.postal if s0 else "",
                 "city": s0.city if s0 else "", "place": f"{s0.country} {s0.postal} {s0.city}".strip() if s0 else "",
                 "vehicle": f"{vehicle.get('start_country', '')} {vehicle.get('start_postal', '')} {vehicle.get('start_city', '')}".strip(),
                 "prev_end": {k: prev[k] for k in ("country", "postal", "city")} if prev else None}
        return jsonable({"stops": rows, "problems": problems, "evaluated": e is not None, "why": why, "start": start})

    def simulator_seed(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None, route: dict | None, mode: str = "continue",
                       return_to: dict | None = None) -> dict:
        """Dane do przekazania wariantu z Kalkulatora do Symulatora (praca dalej na jego podstawie).

        ``mode="continue"``: zlecenia wariantu (bez anulowanych) idą do Symulatora jako **zlecenia posiadane** (obowiązkowe w każdym wariancie), punkty dodatkowe jako
        punkty dodatkowe, a start i data wyjazdu są takie jak trasy - Symulator dobiera do nich nowe zlecenia z giełdy i liczy nowy ranking.
        ``mode="return"``: **trasa powrotna** - start w miejscu ostatniego rozładunku wariantu (i po jego zakończeniu), bez zleceń posiadanych, z miejscem powrotu
        (``return_to`` albo baza pojazdu, a bez niej start trasy). Miejsce powrotu można dodać też do ``continue``. Zwraca słownik do ``SimService.apply_seed``."""
        if mode not in ("continue", "return"):
            raise ValueError("Nieznany tryb przekazania do Symulatora.")
        plan = self._plan(vrow)
        active = [o for o in plan["orders"] if not o.get("cancelled")]
        if not active:
            raise ValueError("Wariant nie ma zleceń (poza anulowanymi), więc nie ma na czym oprzeć wyszukiwania w Symulatorze.")
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e, _why, _ = evaluate_plan(ctx, plan, vehicle, chain)
        s0 = e.v.stops[0] if e is not None and e.v.stops and e.v.stops[0].kind == "S" else None
        own = plan.get("start") or {}
        route_start = ({"country": s0.country, "postal": s0.postal} if s0 else
                       {"country": own["country"], "postal": own["postal"]} if own.get("country") and own.get("postal") else None)
        end = end_point(plan, ctx.geocode)
        base = ({"country": str(vehicle.get("start_country") or "").upper(), "postal": str(vehicle.get("start_postal") or "")}
                if vehicle.get("start_country") and vehicle.get("start_postal") else route_start)
        day = lambda x: str(x)[:10] if x else ""
        owned, points = [], []
        if mode == "continue":
            owned = [{"client": o.get("client") or "", "country": o.get("start_country") or "", "postal": o.get("start_postal") or "", "city": o.get("start_city") or "",
                      "drop_country": o.get("end_country") or "", "drop_postal": o.get("end_postal") or "", "drop_city": o.get("end_city") or "",
                      "ldm": o.get("ldm"), "weight": o.get("weight_t"), "price": ws.order_revenue(o) or None,
                      "date": day(o.get("load_date")), "unload_date": day(o.get("unload_date"))} for o in active]
            points = [{"country": s["country"], "postal": s["postal"], "desc": s.get("city") or s.get("note") or "", "ldm": None, "weight": None, "price": None, "date": "",
                       "drop_country": "", "drop_postal": "", "drop_desc": ""} for s in plan["stops"] if s["kind"] == "W" and s.get("country") and s.get("postal")]
            origin = route_start
            start_at = plan.get("start_at") or None
            back = return_to
        else:
            origin = {"country": end["country"], "postal": end["postal"]} if end else None
            last = max((day(o.get("unload_date")) for o in active), default="")
            start_at = from_h(e.sch.end_h).isoformat(timespec="minutes") if e is not None else (f"{last}T08:00" if last else None)
            back = return_to or base
        back = {"country": str(back["country"]).upper(), "postal": str(back["postal"]).strip()} if back and back.get("country") and back.get("postal") else None
        return jsonable({"mode": mode, "owned": owned, "points": points, "origin": origin, "start_at": start_at, "return_to": back,
                         "info": {"mode": mode, "route": route["code"] if route else "", "variant": vrow.get("label") or "", "vehicle": vehicle.get("name") or "",
                                  "orders": [o["id"] for o in active], "origin": origin, "return_to": back, "start_at": start_at}})

    def optimize_stops(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None = None, route: dict | None = None) -> dict:
        """Układa kolejność punktów trasy (bez zapisu): kandydatów szuka po odległościach z macierzy, a wybiera po prawdziwych trasach
        (zysk, a przy włączonych oknach czasowych także mieszczenie się w terminach). Zwraca ``order`` w postaci jak w ``PUT /stops``
        (lista dotychczasowych indeksów w nowej kolejności) i ``version`` planu, dla którego policzono - zapis robi wywołujący z kontrolą wersji.
        Punkty dodatkowe zostają na swoich pozycjach; załadunek jest przed rozładunkiem, a naczepa nie przekracza LDM ani tonażu auta."""
        import copy
        plan = self._plan(vrow)
        base = {"version": vrow["version"], "changed": False, "order": None, "saved_km": 0.0, "saved_eur": 0.0, "message": ""}
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e0, why, _ = evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", [])
        if e0 is None or len(plan["stops"]) < 3:
            return {**base, "message": "Trasa ma za mało punktów, żeby było co układać."}
        s0 = e0.v.stops[0] if e0.v.stops and e0.v.stops[0].kind == "S" else None
        start = (s0.lat, s0.lon) if s0 else None
        windows = bool(ctx.vals["s_win"])
        ok0 = (not windows) or e0.sch.feasible
        n = len(plan["stops"])
        cur_len = route_order.sequence_length(plan, list(range(n)), start)
        cands = route_order.best_orders(plan, start, float(vehicle["max_ldm"]), float(vehicle["max_weight_t"]),
                                        bound=None if not ok0 else cur_len)
        if not cands:
            return {**base, "message": "Kolejność punktów jest już najlepsza."}
        def verify(perm):
            p2 = copy.deepcopy(plan)
            p2["stops"] = [plan["stops"][i] for i in perm]
            p2["vias"] = []                                    # punkty pośrednie dotyczyły dawnych odcinków
            return perm, evaluate_plan(ctx, p2, vehicle, chain)[0]

        best = None
        for perm, e in self.run_parallel([lambda perm=perm: verify(perm) for _d, perm in cands]):      # trasy kandydatów naraz; wybór jak po kolei (remis: pierwszy)
            if e is None:
                continue
            ok = (not windows) or e.sch.feasible
            key = (ok, e.ev["profit"])
            if best is None or key > best[0]:
                best = (key, perm, e)
        if best is None:
            return {**base, "message": "Nie udało się policzyć nowej kolejności."}
        (ok1, profit1), perm, e1 = best
        better = (ok1 and not ok0) or (ok1 == ok0 and profit1 > e0.ev["profit"] + 0.5)
        if not better:
            return {**base, "message": "Kolejność punktów jest już najlepsza" + (" (uwzględniono okna czasowe)." if windows else ".")}
        saved_km, saved_eur = e0.route.km - e1.route.km, profit1 - e0.ev["profit"]
        parts = []
        if saved_km > 0.5:
            parts.append(f"−{saved_km:.0f} km")
        elif saved_km < -0.5:
            parts.append(f"+{-saved_km:.0f} km")
        if abs(saved_eur) >= 0.5:
            parts.append(f"{saved_eur:+.0f} € marży".replace("-", "−"))
        msg = "Ułożono kolejność punktów" + (": " + ", ".join(parts) if parts else "") + ("; teraz mieści się w oknach czasowych" if ok1 and not ok0 else "") + "."
        return {**base, "changed": True, "order": list(perm), "saved_km": round(saved_km, 1), "saved_eur": round(saved_eur, 2), "message": msg}

    def used_order_ids(self, scope: str, owner: str) -> set[str]:
        """Numery zleceń leżących na trasach roboczych i w trakcie (aktywne warianty) wszystkich aut danego trybu pracy - takich nie podpowiadamy drugi raz.
        Zakończone trasy nie liczą się: numery zleceń powtarzają się między wczytaniami ofert, a ich ładunki są już dawno rozwiezione."""
        used: set[str] = set()
        for veh in self.vehicles():
            for r in self.store.list_routes(scope, owner, veh["id"]):
                if r["status"] == "done":
                    continue
                row = self.store.get_variant(r["active_variant_id"]) if r["active_variant_id"] else None
                if row:
                    used.update(o["id"] for o in row["data"].get("orders", []))
        return used

    def suggest_orders(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None, route: dict | None, scope: str, owner: str,
                       max_detour_km: float = 250.0, limit: int = 8) -> dict:
        """„Znajdź doładunek do tej trasy”: zlecenia z puli Symulatora, które da się dołożyć w najtańsze miejsce trasy (załadunek i rozładunek
        w środku kolejności), uporządkowane wg zysku dodatkowego. Kandydatów wybieramy po odległościach z macierzy, a dla najlepszych liczymy
        prawdziwą trasę (zysk po dołożeniu, okna czasowe, limity naczepy). Nic nie zapisuje - zwraca ``version`` planu i pozycje do ``POST /orders``."""
        import copy
        from concurrent.futures import ThreadPoolExecutor

        from .costs import profit as cost_profit
        plan = self._plan(vrow)
        out = {"version": vrow["version"], "current": None, "candidates": [], "considered": 0, "pool": 0, "message": ""}
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e0, why, _ = evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", [])
        if e0 is None:
            return {**out, "message": "Najpierw dodaj do trasy co najmniej jedno zlecenie - wtedy podpowiemy, co jeszcze można w nią wpiąć."}
        out["current"] = {"profit": round(e0.ev["profit"], 2), "km": round(e0.route.km, 1), "revenue": round(e0.ev["revenue"], 2)}
        s0 = e0.v.stops[0] if e0.v.stops and e0.v.stops[0].kind == "S" else None
        start = (s0.lat, s0.lon) if s0 else None
        pool, saved_at = self.store.get_pool(ctx.fmt)
        out["pool"] = len(pool)
        if not pool:
            return {**out, "message": "Pula zleceń jest pusta - wczytaj oferty i wyszukaj doładunki w Symulatorze."}
        used = self.used_order_ids(scope, owner) | {o["id"] for o in plan["orders"]}
        gap = int(ctx.vals.get("s_gap") or 0) or None
        route_loads = [w for w in (date_range(o) for o in plan["orders"]) if w is not None]
        windows = bool(ctx.vals["s_win"])
        n_cargo = sum(1 for s in e0.v.stops if s.kind in ("L", "U"))
        base_profit = e0.ev["profit"]
        cands = []
        for r in pool:
            if r.get("id") in used or any(r.get(k) is None for k in ("start_lat", "start_lon", "end_lat", "end_lon")):
                continue
            if gap and route_loads:                    # okno załadunku blisko okien zleceń trasy (jak w wyszukiwaniu)
                if min(window_gap_days(date_range(r), x) for x in route_loads) > gap:
                    continue
            price = float(r.get("price_used_eur") or r.get("price_eur") or 0.0)
            ins = route_order.cheapest_insertion(plan, r, start, float(vehicle["max_ldm"]), float(vehicle["max_weight_t"]))
            if ins is None or ins[0] > max_detour_km or price <= 0:
                continue
            delta_km, li, ui = ins
            est = (cost_profit(e0.ev["revenue"] + price, e0.route.km + delta_km, n_cargo + 2, ctx.cost)["profit"] - base_profit)
            cands.append((est, delta_km, li, ui, r, price))
        out["considered"] = len(cands)
        cands.sort(key=lambda x: -x[0])
        top = cands[: max(limit * 2, 10)]

        def verify(item):
            est, delta_km, li, ui, r, price = item
            p2 = copy.deepcopy(plan)
            row = {**r, "price_eur": price, "price_estimated": r.get("price_kind") == "szacunek", "price_note": r.get("price_note") or "",
                   "price_rule": r.get("price_rule") or ""}
            ws.insert_order(p2, row, li, ui)
            e, _w, _p = evaluate_plan(ctx, p2, vehicle, chain)
            return item, e, ws.validate(p2, vehicle["max_ldm"], vehicle["max_weight_t"])     # odrzuca tylko błędy planu, nie ostrzeżenia o danych

        with ThreadPoolExecutor(max_workers=4) as ex:
            checked = list(ex.map(verify, top))
        res = []
        for (est, delta_km, li, ui, r, price), e, problems in checked:
            if e is None:
                continue
            feasible = (not windows) or e.sch.feasible
            # pogarsza terminy: dotychczasowa trasa mieściła się w oknach, a po dołożeniu przestaje (trasa już poza oknami nie jest winą kandydata -
            # wtedy pokazujemy tylko, o ile godzin rośnie największe spóźnienie)
            worsens = windows and not e.sch.feasible and e0.sch.feasible
            late_delta = round(e.sch.max_late_h - e0.sch.max_late_h, 1) if windows and not e.sch.feasible else 0.0
            res.append({
                "id": r["id"], "client": r.get("client") or "", "price": round(price, 2),
                "start": f"{r.get('start_country', '')} {r.get('start_postal', '')} {r.get('start_city') or ''}".strip(),
                "end": f"{r.get('end_country', '')} {r.get('end_postal', '')} {r.get('end_city') or ''}".strip(),
                "ldm": r.get("ldm"), "weight_t": r.get("weight_t"), "load_date": r.get("load_date"), "unload_date": r.get("unload_date"),
                "price_estimated": r.get("price_kind") == "szacunek", "price_note": r.get("price_note") or "", "price_rule": r.get("price_rule") or "",
                "oversize": oversize_reason(r.get("description")),
                "over_std": over_std_reason(r.get("ldm"), r.get("weight_t"), ctx.cargo), "extra_points": quality.order_extra_points(r), "needs": quality.order_needs(r), "tiny": quality.tiny_load(r.get("ldm"), r.get("weight_t")),
                "add_km": round(e.route.km - e0.route.km, 1), "delta_profit": round(e.ev["profit"] - base_profit, 2),
                "profit_after": round(e.ev["profit"], 2), "feasible": bool(feasible), "worsens_windows": bool(worsens), "late_delta_h": late_delta, "problems": problems,
                "late_h": round(e.sch.max_late_h, 1) if windows and not e.sch.feasible else 0.0,
                "load_at": li, "unload_at": ui,
            })
        res = [x for x in res if not x["problems"]]
        res.sort(key=lambda x: (x["worsens_windows"], -x["delta_profit"]))
        out["candidates"] = res[:limit]
        if not res:
            out["message"] = ("Żadne zlecenie z puli nie mieści się w tej trasie (limit objazdu, naczepa albo terminy)." if cands or pool
                              else "Brak pasujących zleceń.")
        return out

    def apply_stops(self, variant_id: int, version: int, order: list[int], remove: list[int], notes: dict, user: str) -> int:
        """Nowa kolejność punktów (``order`` = dotychczasowe indeksy w nowej kolejności), usunięcia (``remove``) i uwagi punktów dodatkowych."""
        def mutate(plan: dict) -> None:
            n = len(plan["stops"])
            if any(not (0 <= i < n) for i in list(order) + list(remove)):
                raise ValueError("Nieprawidłowy numer punktu.")
            numbers = [float(order.index(i) + 1) if i in order else float(i + 1) for i in range(n)]
            deletes = [i in set(remove) for i in range(n)]
            note_list = [notes.get(str(i), plan["stops"][i].get("note", "")) if plan["stops"][i]["kind"] == "W" else "" for i in range(n)]
            ws.apply_stop_edits(plan, numbers, deletes, note_list)
        return self.edit_variant(variant_id, version, mutate, user)

    def add_waypoint(self, ctx: WsCtx, variant_id: int, version: int, country: str, postal: str, city: str, note: str,
                     position: int | None, user: str) -> int:
        country, postal = validate.country(country, "Kraj punktu"), validate.postal(postal, "Kod punktu")
        if not country or not postal:
            raise ValueError("Podaj dwuliterowy kod kraju i kod pocztowy.")
        lat, lon = ctx.geocode(country, postal.strip())
        return self.edit_variant(variant_id, version, lambda p: ws.add_waypoint(p, country, postal, city, lat, lon, note, position), user)

    def edit_vias(self, ctx: WsCtx, vehicle: dict, variant_id: int, version: int, event: dict, user: str,
                  routes: list[dict] | None = None, route: dict | None = None) -> int:
        """Punkty pośrednie trasy (przeciąganie na mapie): add_via {leg, lat, lon} | move_via {id, lat, lon} | remove_via {id} | reset."""
        row = self.store.get_variant(variant_id)
        if row is None:
            raise PlanConflict(None)
        if row["version"] != version:
            raise PlanConflict(row)
        self.check_editable(row)                                  # nie liczymy trasy, jeśli zmiana i tak jest zablokowana
        plan = self._plan(row)
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e, why, _ = evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", [])
        if e is None:
            raise ValueError("Trasy nie da się jeszcze policzyć - punkty pośrednie wymagają trasy.")

        def mutate(p: dict) -> None:
            new = apply_edit(e.vias, event, e.route)
            p["vias"] = [{"leg": v.leg, "lat": v.lat, "lon": v.lon} for v in new]
        return self.edit_variant(variant_id, version, mutate, user)

    ORDER_DATA_FIELDS = ("client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
                         "load_date", "unload_date", "ldm", "weight_t", "price_eur", "note", "extra_pay_eur", "distance_km")

    def update_order_data(self, ctx: WsCtx, variant_id: int, version: int, order_id: str, fields: dict, user: str) -> dict:
        """Poprawia dane zlecenia (kody, daty, LDM, waga…). Zmiana kraju/kodu ustala współrzędne od nowa i czyści punkty pośrednie.
        Zmiany wspólnych pól zapisują się też na liście zleceń (``lists`` w odpowiedzi)."""
        result: dict = {}
        changes: list[tuple[dict, dict]] = []
        fields = validate.order_values(fields)

        def mutate(plan: dict) -> None:
            if not any(o["id"] == order_id for o in plan["orders"]):
                raise ValueError("Nie ma takiego zlecenia w wariancie.")
            rows = []
            before = None
            for o in plan["orders"]:
                if o["id"] == order_id:
                    before = dict(o)
                    o = {**o, **{k: v for k, v in fields.items() if k in self.ORDER_DATA_FIELDS}}
                    if ("ldm" in fields or "weight_t" in fields) and ctx.cargo.t_per_ldm:         # 1 LDM = 1,75 t: waga większa niż wynika z LDM podnosi LDM
                        fixed = cargo.effective_ldm(o.get("ldm"), o.get("weight_t"), ctx.cargo.t_per_ldm)
                        if fixed is not None and abs(fixed - float(o.get("ldm") or 0.0)) > 1e-9:
                            result["ldm_recalc"] = {"from": o.get("ldm"), "to": fixed, "weight_t": o.get("weight_t"), "t_per_ldm": ctx.cargo.t_per_ldm}
                            o["ldm"] = fixed
                rows.append(o)
            result.update(ws.update_orders(plan, rows, geocode=ctx.geocode))
            after = next((o for o in plan["orders"] if o["id"] == order_id), None)
            if before is not None and after is not None:
                changes.append((before, after))
        v = self.edit_variant(variant_id, version, mutate, user)
        return {"version": v, **result, "lists": self._sync_changes(ctx, changes, user, variant_id)}

    def parse_exchange_text(self, ctx: WsCtx, text: str) -> dict:
        """Oferty skopiowane z giełdy (Timocom: wiersze, Trans.eu: bloki i karty) -> pola zlecenia do formularza „Dodaj zlecenie” (bez zapisu).
        Czyta wszystko, co parser rozpoznaje: kody i miejscowości, daty i okna godzinowe, wagę, LDM, dystans, cenę (waluty obce po bieżących kursach),
        zleceniodawcę, typ (FTL/LTL), pojazd, nadwozie, dodatki, opis i termin płatności (karta Trans.eu). ``defaults`` = co parser uzupełnił sam
        (np. brak wagi), a ``missing`` = czego w tekście nie było i użytkownik powinien dopisać."""
        from . import parsers
        text = (text or "")[:200_000]
        raw = parsers.parse_raw(text) if text.strip() else []
        if not raw:
            return {"orders": [], "source": ""}
        v = ctx.vals
        source = parsers.detect_source(raw)
        df = parsers.to_dataframe(raw, source, pln_per_eur=float(v["s_pln"]), gbp_eur=float(v["s_gbp"]), chf_eur=float(v["s_chf"]), keep_fx=True,
                                  t_per_ldm=ctx.cargo.t_per_ldm or cargo.T_PER_LDM, max_ldm=ctx.cargo.max_ldm, max_weight_t=ctx.cargo.max_weight_t)
        df = cargo.apply_cargo_rules(df, ctx.cargo)          # waga większa niż wynika z LDM: LDM = tony / 1,75 (notatka w ``defaults``)
        orders = []
        for o, (_, r) in zip(raw, df.iterrows()):
            def num(x):
                return None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)

            def window(a, b):                                     # 00:00-23:59:59 to „cały dzień” (sama data) - nie okno godzinowe
                if pd.isna(a) or pd.isna(b):
                    return None, None
                if a.hour == a.minute == 0 and b.hour == 23 and b.minute == 59:
                    return None, None
                return a.isoformat(timespec="minutes"), b.isoformat(timespec="minutes")
            lf, lt = window(r["load_from"], r["load_to"])
            uf, ut = window(r["unload_from"], r["unload_to"])
            defaults = [x.strip() for x in str(r["defaults_used"] or "").split(", ") if x.strip()]
            price, client = num(r["price_eur"]), str(r["client"] or "").strip()
            missing = [name for name, absent in (("zleceniodawca", not client), ("fracht", price is None), ("data załadunku", r["load_date"] is None),
                                                ("data rozładunku", r["unload_date"] is None)) if absent]
            desc = " · ".join(x for x in (r["vehicles"], r["body"], f"dodatki: {r['extras']}" if r["extras"] else "", r["description"]) if x)
            orders.append({
                "source": source, "client": client,
                "start_country": r["start_country"], "start_postal": r["start_postal"], "start_city": r["start_city"],
                "end_country": r["end_country"], "end_postal": r["end_postal"], "end_city": r["end_city"],
                "load_date": r["load_date"].isoformat() if r["load_date"] is not None else None,
                "unload_date": r["unload_date"].isoformat() if r["unload_date"] is not None else None,
                "load_from": lf, "load_to": lt, "unload_from": uf, "unload_to": ut,
                "weight_t": num(r["weight_t"]), "ldm": num(r["ldm"]), "distance_km": num(r["distance_km"]), "price_eur": price,
                "price_orig": num(r.get("price_orig")), "price_cur": r.get("price_cur") or None,
                "load_type": r["load_type"] or "", "description": desc,
                "pay_term_days": o.pay_term_days if o.pay_term_days in ws.PAY_TERMS else None,
                "status": r["status"], "defaults": defaults, "missing": missing,
            })
        return jsonable({"orders": orders, "source": source})

    def clear_variant(self, variant_id: int, version: int, user: str) -> int:
        def mutate(plan: dict) -> None:
            plan.update(ws.new_plan(plan.get("name", "")))
            plan["start_at"] = None
        return self.edit_variant(variant_id, version, mutate, user)

    def copy_variant(self, variant_id: int, vehicle_id: int, to_scope: str, to_owner: str, user: str) -> tuple[int, int]:
        """Kopia wariantu jako nowa trasa w drugim trybie pracy (grupowym/osobistym) tego samego auta."""
        row = self.store.get_variant(variant_id)
        if row is None:
            raise PlanConflict(None)
        return self.store.create_route(to_scope, to_owner, vehicle_id, self._plan(row), by=user)
