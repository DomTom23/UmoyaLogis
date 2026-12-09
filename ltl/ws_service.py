"""Usługa Kalkulatora dla API (React): lista tras auta z tabelą w układzie arkusza, edycje z kontrolą wersji, dane mapy.

Bez zależności od Streamlita i FastAPI - tylko ``ltl``. Interfejs HTTP to ``api/app.py``."""
from __future__ import annotations

import copy
import math
import threading
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

import pandas as pd

from . import route_sheet as rsh
from . import runtime
from . import workspace as ws
from .geo import Geocoder
from .routing import LRUCache
from .route_edit import apply_edit
from .schedule import ScheduleParams, from_h
from .variant_detail import stop_table
from .settings import DEFAULT_FORMAT, load_global
from .storage import PlanConflict, Store
from .ws_eval import Eval, calendar_days, end_point, evaluate_plan, make_route_fn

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

    @property
    def sig(self) -> tuple:
        return (self.fmt, tuple(sorted((k, str(v)) for k, v in self.vals.items() if k.startswith("s_") or k == "opt_online")))


class WorkspaceService:
    def __init__(self, store: Store, valhalla_url: str | None = None):
        self.store = store
        self.valhalla_url = valhalla_url
        self._sheet_cache: dict = {}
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
            vid = (selected or {}).get(r["id"]) or r["active_variant_id"]
            row = self.store.get_variant(vid) if vid else None
            if not row:
                continue
            plan = self._plan(row)
            end = rsh.end_of(plan, ctx.place)
            if end["place"] != "—":
                return {**end, "start": end_point(plan, ctx.geocode)}
        return {"place": self._vehicle_place(ctx, vehicle), "date": None, "start": None}

    def _chain(self, ctx: WsCtx, vehicle: dict, routes: list[dict] | None, route: dict | None, plan: dict,
               selected: dict | None = None) -> dict | None:
        """Start z końca poprzedniej trasy (do ``evaluate_plan``); None, gdy wariant ma własny start albo wymusza bazę auta albo nie ma poprzedniej trasy."""
        if plan.get("start") or plan.get("start_base") or not routes or not route:
            return None
        return self.prev_end(ctx, vehicle, routes, route, selected)["start"]

    def variant_sheet(self, ctx: WsCtx, vehicle: dict, routes: list[dict], route: dict, vrow: dict,
                      prev: dict | None = None, selected: dict | None = None) -> dict:
        plan = self._plan(vrow)
        prev = prev or self.prev_end(ctx, vehicle, routes, route, selected)
        # w kluczu wszystko, od czego zależy arkusz poza planem i ustawieniami: poprzednia trasa oraz dane pojazdu (limity naczepy -> ostrzeżenia
        # o przeładowaniu, miejsce startu -> km dojazdu); bez tego po edycji auta arkusz zostawał stary do restartu
        veh_sig = tuple(vehicle.get(k) for k in ("max_ldm", "max_weight_t", "start_country", "start_postal", "start_city"))
        st = prev.get("start") or {}
        chain_sig = tuple(st.get(k) if k not in ("lat", "lon") or st.get(k) is None else round(st[k], 5) for k in ("country", "postal", "lat", "lon"))
        key = (vrow["id"], vrow["version"], ctx.sig, prev["place"], str(prev["date"]), veh_sig, chain_sig)
        with self._lock:
            hit = self._sheet_cache.get(key)
        if hit is None:
            hit = self._build_sheet(ctx, vehicle, route, vrow, plan, prev)
            if not (hit.get("route_info") or {}).get("straight_legs"):    # linia prosta po awarii serwera tras: arkusza nie zapamiętujemy
                with self._lock:
                    if len(self._sheet_cache) > 400:
                        self._sheet_cache.clear()
                    self._sheet_cache[key] = hit
        out = dict(hit)          # płytka kopia: poniżej nadpisujemy tylko pola najwyższego poziomu, a zagnieżdżone dane są tylko do odczytu
        variants = self.store.list_variants(route["id"])
        out["route_id"], out["code"], out["seq"] = route["id"], route["code"], route["seq"]
        out["active_variant_id"] = route["active_variant_id"]
        out["variants"] = [{"id": v["id"], "label": v["label"], "n_orders": v["n_orders"],
                            "active": v["id"] == route["active_variant_id"]} for v in variants]
        return out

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
        shown_prev = {"place": self._vehicle_place(ctx, vehicle), "date": prev.get("date")} if plan.get("start_base") else prev
        route_row, order_rows, end = rsh.build_sheet(route["code"], plan, e.ev if e else None, e.route.km if e else None,
                                                     calendar_days(e), shown_prev, ctx.place, depart)
        info = None
        cost = None
        sched = None
        crossings = []
        if e is not None:
            r = e.route
            info = {"km": r.km, "hours": r.hours, "provider": r.provider, "real": r.has_real, "error": r.error,
                    "straight_legs": list(r.straight_legs), "notes": r.notes}
            ev = e.ev
            cost = {k: ev.get(k) for k in ("revenue", "total", "profit", "fuel", "tolls", "labor", "fees", "idle_cost", "days",
                                           "drive_h", "loaded_km", "empty_km", "manual_fees")}
            cost["peak_ldm"], cost["peak_weight_t"] = e.v.peak_ldm, e.v.peak_weight_t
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
                       "speed_kmh": v["s_speed"], "handling_h": v["s_hand"], "channel_eur": v["s_chan"], "tunnel_eur": v["s_tun"], "windows": bool(v["s_win"])}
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
            "row": route_row, "children": children, "evaluated": e is not None, "why": why, "problems": problems,
            "route_info": info, "cost": cost, "schedule": sched, "crossings": crossings,
            "paid_sections": plan.get("paid_sections", []), "end": end, "end_point": end_point(plan, ctx.geocode) if plan["orders"] else None,
            "assumptions": assumptions, "start": start_info, "estimated_orders": estimated,
            "orders": [{k: od.get(k) for k in ("id",) + self.ORDER_DATA_FIELDS} for od in plan["orders"]],
            "limits": {"max_ldm": vehicle["max_ldm"], "max_weight_t": vehicle["max_weight_t"]},
        })

    def fleet(self, ctx: WsCtx, vehicle: dict, scope: str, owner: str, selected: dict | None = None) -> list[dict]:
        """Wszystkie trasy auta (kolejność jazdy) - dla każdej wybrany lub aktywny wariant; koniec trasy = początek następnej."""
        routes = self.store.list_routes(scope, owner, vehicle["id"])
        out, prev = [], None
        for r in routes:
            vid = (selected or {}).get(r["id"]) or r["active_variant_id"]
            vrow = self.store.get_variant(vid) if vid else None
            if vrow is None:
                continue
            if prev is None:
                prev = self.prev_end(ctx, vehicle, routes, r, selected)
            sheet = self.variant_sheet(ctx, vehicle, routes, r, vrow, prev=prev, selected=selected)
            out.append(sheet)
            if sheet["children"]:
                prev = {"place": sheet["end"]["place"], "date": date.fromisoformat(sheet["end"]["date"]) if sheet["end"]["date"] else None,
                        "start": sheet.get("end_point")}
        return out

    # ------------------------------------------------------------ mapa
    def map_data(self, ctx: WsCtx, vehicle: dict, vrow: dict, routes: list[dict] | None = None, route: dict | None = None) -> dict:
        plan = self._plan(vrow)
        chain = self._chain(ctx, vehicle, routes, route, plan)
        e, why, _ = evaluate_plan(ctx, plan, vehicle, chain) if plan["orders"] else (None, "empty", [])
        if e is None:
            return {"stops": [], "legs": [], "vias": [], "why": why}
        stops = [{"kind": s.kind, "order_id": s.order_id, "lat": s.lat, "lon": s.lon, "country": s.country, "postal": s.postal,
                  "city": s.city} for s in e.v.stops]
        legs = [[[float(p[0]), float(p[1])] for p in (leg.shape or [])] for leg in e.route.legs]
        return jsonable({"stops": stops, "legs": legs, "vias": [{"id": v.id, "leg": v.leg, "lat": v.lat, "lon": v.lon} for v in e.vias],
                         "straight_legs": list(e.route.straight_legs), "error": e.route.error, "notes": e.route.notes, "why": ""})

    # ------------------------------------------------------------ edycje z kontrolą wersji
    def edit_variant(self, variant_id: int, version: int, mutate: Callable[[dict], None], user: str) -> int:
        """Wczytuje wariant, stosuje zmianę i zapisuje z kontrolą wersji. Zwraca nową wersję; PlanConflict przy konflikcie."""
        row = self.store.get_variant(variant_id)
        if row is None:
            raise PlanConflict(None)
        if row["version"] != version:
            raise PlanConflict(row)
        plan = self._plan(row)
        mutate(plan)
        return self.store.save_variant(variant_id, plan, version, user)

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
        def mutate(plan: dict) -> None:
            by_id = {o["id"]: o for o in plan["orders"]}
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
        return self.edit_variant(variant_id, version, mutate, user)

    def set_paid_sections(self, variant_id: int, version: int, sections: list[dict], user: str) -> int:
        clean = rsh.clean_paid_sections(sections)
        return self.edit_variant(variant_id, version, lambda p: p.__setitem__("paid_sections", clean), user)

    def set_settings(self, variant_id: int, version: int, label: str | None, note: str | None, start_at: str | None,
                     user: str) -> int:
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

    def set_start(self, ctx: WsCtx, variant_id: int, version: int, start: dict | None, start_at: str | None, user: str,
                  base: bool = False) -> int:
        """Punkt startowy trasy i data wyjazdu z niego. ``start`` = {country, postal, city} albo None (start automatyczny: koniec poprzedniej
        trasy auta, a bez niej miejsce startu pojazdu); ``base`` = wymuś start z bazy (miejsca startu pojazdu) mimo poprzedniej trasy;
        ``start_at`` = data i godzina wyjazdu (puste = automatycznie, tak by zdążyć na pierwszy załadunek)."""
        new = None
        if start and not base:
            country, postal = str(start.get("country", "")).strip().upper(), str(start.get("postal", "")).strip()
            if len(country) != 2 or not postal:
                raise ValueError("Podaj dwuliterowy kod kraju i kod pocztowy punktu startowego.")
            lat, lon = ctx.geocode(country, postal)
            new = {"country": country, "postal": postal, "city": str(start.get("city", "")).strip(), "lat": lat, "lon": lon}
        if start_at:
            datetime.fromisoformat(start_at)                      # zła data = ValueError (400)

        def mutate(plan: dict) -> None:
            if new != plan.get("start") or bool(plan.get("start_base")) != bool(base):
                plan["start"] = new
                plan["start_base"] = bool(base)
                plan["vias"] = [v for v in plan["vias"] if int(v["leg"]) != 0]   # punkty pośrednie pierwszego odcinka dotyczyły starej drogi
            plan["start_at"] = start_at or None
        return self.edit_variant(variant_id, version, mutate, user)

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
        country = country.strip().upper()
        if len(country) != 2 or not postal.strip():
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
        """Poprawia dane zlecenia (kody, daty, LDM, waga…). Zmiana kraju/kodu ustala współrzędne od nowa i czyści punkty pośrednie."""
        result: dict = {}

        def mutate(plan: dict) -> None:
            if not any(o["id"] == order_id for o in plan["orders"]):
                raise ValueError("Nie ma takiego zlecenia w wariancie.")
            rows = []
            for o in plan["orders"]:
                if o["id"] == order_id:
                    o = {**o, **{k: v for k, v in fields.items() if k in self.ORDER_DATA_FIELDS}}
                rows.append(o)
            result.update(ws.update_orders(plan, rows, geocode=ctx.geocode))
        v = self.edit_variant(variant_id, version, mutate, user)
        return {"version": v, **result}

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
