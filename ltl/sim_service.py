"""Usługa Symulatora dla API (React): ustawienia, wczytanie ofert, kwalifikacja zleceń i ranking wariantów.

Bez zależności od interfejsu (jak ``ws_service``). Symulator w Streamlicie (``calculator.py``) robi to samo w swoim skrypcie;
tu ta logika jest wyjęta do wywołań, które może obsłużyć dowolny frontend. Stan analizy trzyma serwer (``analysis_id`` ->
tabela zleceń po kwalifikacji i ranking), a klient przysyła tylko identyfikator - wyniki ``search`` bierze z tej samej analizy.
"""
from __future__ import annotations

import base64
import dataclasses
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

import numpy as np
import pandas as pd

from . import runtime
from .cargo import CargoRules
from .costs import CostParams, profit
from .duplicates import DupParams
from .eligibility import ALL_BODIES, DEFAULT_BODIES, FleetProfile, is_ftl
from .geo import ROAD_FACTOR, Geocoder, haversine_km
from .ingest import UnreadableFile, append_orders, clean_edited, parse_sources_report, read_source
from .mapview import simplify_shape
from .optimizer import OptimizerParams, Stop, TimeCtx, find_best_combinations
from .ordertable import filter_orders
from .ownpoints import build_extra_points
from .pipeline import analyze_orders
from .parsers import COLUMNS, FX_COLUMNS, reprice_foreign
from .pricing import DEFAULT_RULES, DIRECTION_LABELS, RULE_COLUMNS, ShortRule, frame_to_rules, rules_to_frame
from .ranking import Ranked, crossing_text, rank_by_real_routes, schedule_text
from .route_edit import evaluate_route, route_for_variant
from .routing import LRUCache
from .runtime import RouteConfig
from .sample import SAMPLE_TEXT
from .schedule import from_h, order_windows
from .settings import (COUNTRY_KEY, DEFAULT_FORMAT, FORMAT_KEYS, GLOBAL_KEYS, RULES_KEY, SETTING_KEYS, global_part, load_global, sanitize,
                       settings_ui)
from .storage import OUTCOMES, Store
from .ws_eval import make_route_fn
from .ws_service import jsonable

ROUTE_CACHE = LRUCache(600)
MAX_ANALYSES = 8                      # tyle analiz (tabel po kwalifikacji z rankingami) pamięta serwer naraz


class AnalysisGone(KeyError):
    """Analiza wygasła (restart serwera albo wyparta przez nowsze): klient wczytuje dane od nowa."""


@dataclass
class SimParams:
    """Parametry obliczeń zbudowane z ustawień (wartości formatu + ustawienia wspólne)."""
    values: dict
    cost: CostParams
    fleet: FleetProfile
    dup: DupParams
    rules: tuple
    short: ShortRule
    use_est: bool
    est_ratio: float
    opt: OptimizerParams
    rcfg: RouteConfig
    n_check: int
    top_n: int
    cargo: CargoRules = CargoRules()          # przelicznik t/LDM, zaznaczanie ciężkich ofert i limity zestawu
    min_offer_eur: float = 0.0                # oferty z ceną poniżej tej kwoty wycenia się szacunkiem (0 = wyłączone)


def effective_var_radius(values: dict) -> float:
    """Zapora w wariancie nie może być mniejsza niż promień punktu na mapie (0 = wyłączona)."""
    var, geo = float(values["s_dvar"]), float(values["s_dgeo2"])
    return max(var, geo) if var > 0 else 0.0


def build_params(values: dict, rules_records: list | None, valhalla_url: str | None = None) -> SimParams:
    cost = runtime.cost_params(values)
    frame = pd.DataFrame(rules_records, columns=list(rules_to_frame(DEFAULT_RULES).columns)) if rules_records \
        else rules_to_frame(DEFAULT_RULES)
    agg = bool(values["s_dagg"])
    dup = DupParams(enabled=bool(values["s_dup"]), prefix_len=int(values["s_dpre"]), geo_radius_km=float(values["s_dgeo2"]),
                    city_match=agg, date_windows=agg, chain=agg, var_radius_km=effective_var_radius(values))
    fleet = FleetProfile(semi_trailer_only=bool(values["s_semi"]), accepted_bodies=tuple(values["s_bodies"]), adr=bool(values["s_adr"]),
                         tail_lift=bool(values["s_lift"]), exclude_cabotage=bool(values["s_cab"]), allow_ftl=bool(values["s_ftl"]))
    cargo = runtime.cargo_rules(values)
    opt = OptimizerParams(max_detour_km=values["s_detour"], max_ldm=cargo.max_ldm, max_weight_t=cargo.max_weight_t,
                          top_n=max(values["s_ncheck"], values["s_topn"]),
                          hard_cap_orders=values["s_maxord"], max_load_date_gap_days=int(values["s_gap"]) or None,
                          dup_radius_km=dup.var_radius_km if dup.enabled else 0.0)
    return SimParams(values, cost, fleet, dup, frame_to_rules(frame), runtime.short_rule(values), bool(values["s_est"]), float(values["s_estratio"]), opt,
                     runtime.route_config(values, valhalla_url), int(values["s_ncheck"]), int(values["s_topn"]), cargo, float(values["s_minprice"]))


# ---------------------------------------------------------------- tabela <-> JSON
def rows_to_frame(rows: list[dict]) -> pd.DataFrame:
    """Wiersze z JSON (daty jako teksty) -> tabela zleceń w układzie ``parsers.COLUMNS``."""
    df = pd.DataFrame(rows).reindex(columns=COLUMNS + list(FX_COLUMNS))      # kwota i waluta z oferty (do przeliczania po zmianie kursu)
    for c in ("load_date", "unload_date"):
        df[c] = [None if pd.isna(x) else x.date() for x in pd.to_datetime(df[c], errors="coerce", format="ISO8601")]
    return df


def sanitize_orders(df: pd.DataFrame) -> pd.DataFrame:
    """Dane z przeglądarki są niezaufane: numery zleceń muszą być unikalne, a liczby w rozsądnych granicach (optymalizator
    i tabele zakładają dodatnie LDM i wagę oraz dystans w km - absurdalne wartości psułyby ranking albo przeciążały obliczenia)."""
    df = df.copy()
    seen: dict[str, int] = {}
    ids = []
    for i in df["id"]:
        n = seen.get(i, 0) + 1
        seen[i] = n
        ids.append(i if n == 1 else f"{i}#{n}")
    df["id"] = ids
    df["ldm"] = df["ldm"].clip(lower=0.0, upper=100.0)
    df["weight_t"] = df["weight_t"].clip(lower=0.0, upper=200.0)
    df.loc[(df["distance_km"] <= 0) | (df["distance_km"] > 30000), "distance_km"] = float("nan")
    df.loc[df["price_eur"] > 1e7, "price_eur"] = float("nan")
    return df


def frame_to_rows(df: pd.DataFrame) -> list[dict]:
    return jsonable(df.astype(object).where(df.notna(), None).to_dict("records"))


class SimService:
    def __init__(self, store: Store, valhalla_url: str | None = None):
        self.store = store
        self.valhalla_url = valhalla_url
        self._analyses: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ ustawienia
    def formats(self) -> list[str]:
        return [DEFAULT_FORMAT] + [n for n in self.store.list_formats() if n != DEFAULT_FORMAT]

    def format_name(self, fmt: str | None) -> str:
        return fmt if fmt in self.formats() else DEFAULT_FORMAT

    def _values(self, fmt: str) -> tuple[dict, list | None]:
        """Wartości ustawień formatu (z wspólnymi) i reguły cen szacunkowych."""
        glob = load_global(self.store)
        raw = self.store.get_format(fmt) or {}
        vals = runtime.format_values(raw, glob)
        # nadwozia: format bez tego ustawienia dostaje domyślne, ale świadomie pusta lista zostaje pusta (brak ograniczenia)
        vals["s_bodies"] = [b for b in vals["s_bodies"] if b in ALL_BODIES] if "s_bodies" in raw else list(DEFAULT_BODIES)
        return vals, glob.get(RULES_KEY)

    def params(self, fmt: str | None) -> SimParams:
        values, rules = self._values(self.format_name(fmt))
        return build_params(values, rules, self.valhalla_url)

    def settings_state(self, fmt: str | None, admin: bool = True) -> dict:
        name = self.format_name(fmt)
        values, rules = self._values(name)
        keys = [k for k in SETTING_KEYS if k not in ("opt_online", "opt_drop", "opt_history", "origin_country", "origin_postal")]
        out = {k: values[k] for k in keys}
        out[COUNTRY_KEY] = values[COUNTRY_KEY]                              # tabela stawek wg kraju (lista) - poza SPEC, jak reguły cen
        return {"format": name, "formats": self.formats(), "values": out,
                "rules": rules if rules else rules_to_frame(DEFAULT_RULES).to_dict("records"),
                "rule_columns": list(RULE_COLUMNS), "rule_directions": list(DIRECTION_LABELS.values()), "groups": settings_ui(admin),
                "import": {k: values[k] for k in ("opt_online", "opt_drop", "opt_history", "origin_country", "origin_postal")}}

    def save_settings(self, fmt: str | None, changes: dict, rules: list | None = None, admin: bool = True) -> dict:
        """Zapisuje zmienione ustawienia: osobiste w formacie, wspólne (koszty, kursy, reguły cen) globalnie. Wartości poza zakresem
        są przycinane, a nieznane klucze ignorowane."""
        name = self.format_name(fmt)
        if not admin:                         # ustawienia techniczne (silnik tras, szablon adresu Trans.eu) zmienia tylko administrator
            changes = {k: v for k, v in changes.items() if k not in ("s_provider", "s_transeu_url")}
        current = sanitize(self.store.get_format(name), DEFAULT_BODIES, ALL_BODIES)
        merged = sanitize({**{k: current[k] for k in FORMAT_KEYS}, **{k: v for k, v in changes.items() if k in FORMAT_KEYS}},
                          DEFAULT_BODIES, ALL_BODIES)
        self.store.save_format(name, {k: merged[k] for k in FORMAT_KEYS})
        glob = load_global(self.store)
        new_glob = global_part(sanitize({**glob, **{k: v for k, v in changes.items() if k in GLOBAL_KEYS or k == COUNTRY_KEY}}, DEFAULT_BODIES, ALL_BODIES))
        if rules is not None:           # zapisujemy też niekompletne wiersze (edytor ich nie gubi); do obliczeń `build_params` pomija je
            rec = pd.DataFrame(rules, columns=list(rules_to_frame(DEFAULT_RULES).columns))
            new_glob[RULES_KEY] = rec.astype(object).where(rec.notna(), None).to_dict("records")
        elif glob.get(RULES_KEY) is not None:
            new_glob[RULES_KEY] = glob[RULES_KEY]
        if new_glob != global_part(sanitize(glob)):
            self.store.save_global_settings(new_glob)
        return self.settings_state(name, admin)

    def create_format(self, name: str, from_fmt: str | None) -> str:
        src = sanitize(self.store.get_format(self.format_name(from_fmt)), DEFAULT_BODIES, ALL_BODIES)
        return self.store.save_format(name, {k: src[k] for k in FORMAT_KEYS})

    def delete_format(self, name: str) -> None:
        if name != DEFAULT_FORMAT:
            self.store.delete_format(name)

    # ------------------------------------------------------------------ stan roboczy (przeżywa odświeżenie, nową kartę i inne urządzenie)
    def get_workspace(self, fmt: str | None) -> dict:
        return self.store.get_sim_workspace(self.format_name(fmt)) or {}

    def save_workspace(self, fmt: str | None, data: dict) -> str:
        return self.store.save_sim_workspace(self.format_name(fmt), data)

    def clear_workspace(self, fmt: str | None) -> None:
        self.store.delete_sim_workspace(self.format_name(fmt))

    # ------------------------------------------------------------------ zapisane tabele zleceń
    def list_tables(self) -> list[dict]:
        return frame_to_rows(self.store.list_tables("orders"))

    def save_table(self, name: str, rows: list[dict], overwrite: bool) -> str:
        df = clean_edited(rows_to_frame(rows))
        return self.store.save_orders(name, df, overwrite=overwrite)

    def load_table(self, name: str) -> list[dict]:
        return frame_to_rows(self.store.load_orders(name, with_fx=True))

    def delete_table(self, name: str) -> bool:
        return self.store.delete("orders", name)

    # ------------------------------------------------------------------ historia ofert
    def history(self, f: dict) -> dict:
        token = self.store.version_token()
        flt = dict(clients=f.get("clients") or None, text=f.get("text") or "", from_countries=f.get("from_countries") or None,
                   to_countries=f.get("to_countries") or None, date_from=f.get("date_from") or None, date_to=f.get("date_to") or None,
                   outcome=f.get("outcome") or "")
        h = filter_orders(self.store.query_history(limit=int(f.get("limit") or 3000), **flt), from_codes=f.get("from_codes") or "",
                          to_codes=f.get("to_codes") or "")
        priced = h[h.price_eur.notna()]
        per_ldm = (priced.price_eur / priced.ldm.where(priced.ldm > 0)).dropna()
        per_km = (priced.price_eur / priced.distance_km.where(priced.distance_km > 0)).dropna()
        countries = self.store.history_countries()
        return jsonable({"token": str(token), "total": self.store.history_count(), "rows": frame_to_rows(h), "outcomes": OUTCOMES[1:],
                         "clients": self.store.history_clients(), "from_countries": countries["start"], "to_countries": countries["end"],
                         "stats": {"count": len(h), "median": float(priced.price_eur.median()) if len(priced) else None,
                                   "per_ldm": float(per_ldm.mean()) if len(per_ldm) else None,
                                   "per_km": float(per_km.mean()) if len(per_km) else None}})

    def update_history(self, changes: list[dict]) -> int:
        df = pd.DataFrame(changes, columns=["id", "realized_price_eur", "outcome", "note"])
        df["realized_price_eur"] = pd.to_numeric(df["realized_price_eur"], errors="coerce")
        df["outcome"] = df["outcome"].where(df["outcome"].isin(OUTCOMES), "")
        return self.store.update_history(df)

    # ------------------------------------------------------------------ współrzędne podane ręcznie
    def set_manual_coords(self, codes: list[dict]) -> dict:
        geo, saved, errors = Geocoder(online=False), 0, []
        for c in codes:
            try:
                geo.set_manual(str(c["country"]), str(c["postal"]), float(c["lat"]), float(c["lon"]))
                saved += 1
            except (ValueError, KeyError, TypeError) as e:
                errors.append(f"{c.get('country', '?')} {c.get('postal', '')}: {e}")
        return {"saved": saved, "errors": errors}

    # ------------------------------------------------------------------ krok 1: dane
    def example(self) -> str:
        return SAMPLE_TEXT

    def parse(self, fmt: str | None, text: str, files: list[dict], drop_no_price: bool, keep_history: bool,
              current: list[dict] | None = None, sources: list[dict] | None = None) -> dict:
        """Rozpoznaje oferty z wklejonego tekstu, plików (``{"name", "data"}`` z danymi w base64) i zapamiętanych źródeł tekstowych
        (``sources``: ponowne wczytanie po zmianie kursu walut). Zwraca tabelę, raport źródeł i źródła tekstowe do zapamiętania."""
        p = self.params(fmt)
        named, errors = [("Wklejony tekst", text or "")], []
        named += [(str(x.get("name", "Źródło")), str(x.get("text", ""))) for x in (sources or [])]
        for f in files:
            try:
                named.append((f["name"], read_source(f["name"], base64.b64decode(f["data"]))))
            except (UnreadableFile, ValueError) as e:
                errors.append(f"Plik „{f.get('name', '?')}”: {e}.")
        if not any((len(t) if isinstance(t, pd.DataFrame) else t.strip()) for _, t in named):
            return {"orders": [], "report": [], "errors": errors or [], "recorded": None, "sources": [], "reparsable": True, "fx": {},
                    "empty": "Wklej oferty albo dodaj plik, a potem kliknij „Szukaj doładunków”." if not files
                    else "Z dodanych plików nie udało się odczytać żadnych danych."}
        v = p.values
        df, report = parse_sources_report(named, drop_without_price=drop_no_price, pln_per_eur=v["s_pln"],
                                          gbp_eur=v["s_gbp"], chf_eur=v["s_chf"], keep_fx=True, t_per_ldm=p.cargo.t_per_ldm or 1.75,
                                          max_ldm=p.cargo.max_ldm, max_weight_t=p.cargo.max_weight_t)
        recorded = self.store.record_offers(df) if keep_history and not df.empty else None
        note = ""
        if current:                              # „Dopisz do wczytanych”: nowe oferty łączymy z bieżącą tabelą (razem z poprawkami)
            base = clean_edited(rows_to_frame(current), p.cargo.max_ldm, p.cargo.max_weight_t)
            df, stat = append_orders(base, df)
            note = (f"Dopisano {stat['added']} nowych zleceń do {len(base)} wcześniejszych"
                    + (f" (pominięto {stat['duplicates']} powtórzeń)" if stat["duplicates"] else "") + f". Razem {len(df)}.")
        texts = [{"name": n, "text": t} for n, t in named if isinstance(t, str) and t.strip()]
        return {"orders": frame_to_rows(df), "report": report, "errors": errors, "recorded": recorded, "empty": "", "note": note,
                "sources": texts, "reparsable": all(isinstance(t, str) for _, t in named), "fx": {"pln": v["s_pln"], "gbp": v["s_gbp"], "chf": v["s_chf"]}}

    # ------------------------------------------------------------------ krok 2: kwalifikacja zleceń
    def analyze(self, fmt: str | None, rows: list[dict], online: bool = True, removed: list[str] | None = None) -> dict:
        """Ceny (z oferty / szacunkowe), kwalifikacja do zestawu, duplikaty, położenie i dystans. Wynik pamięta serwer."""
        name = self.format_name(fmt)
        p = self.params(name)
        frame = rows_to_frame(rows) if rows else pd.DataFrame(columns=COLUMNS)
        # ceny w PLN/GBP/CHF zawsze po bieżących kursach (zmiana kursu przelicza oferty bez ponownego wczytania); poprawione ręcznie zostają
        v = p.values
        frame, repriced, fx_legacy = reprice_foreign(frame, v["s_pln"], v["s_gbp"], v["s_chf"])
        df = sanitize_orders(clean_edited(frame, p.cargo.max_ldm, p.cargo.max_weight_t)) if rows else frame
        if removed:
            df = df[~df["id"].isin(set(removed))].reset_index(drop=True)
        if df.empty:
            return {"analysis_id": None, "orders": [], "summary": {"total": 0, "used": 0, "excluded": 0, "reasons": [], "estimated": 0,
                                                                    "unlocated": []}}
        geocoder = Geocoder(online=online)
        orders, use, geo_stats = analyze_orders(df, p.rules, p.use_est, p.fleet, p.dup, p.cost, p.est_ratio, geocoder, short=p.short,
                                                cargo=p.cargo, min_offer_eur=p.min_offer_eur)
        opt_orders = orders[use].assign(price_eur=orders.loc[use, "price_used_eur"])
        self.store.save_pool(name, opt_orders)                   # Kalkulator dodaje stąd zlecenia do tras; pula to zawsze ostatnia analiza (także pusta,
                                                                  # inaczej w Kalkulatorze zostawały zlecenia, które po zmianie ustawień już nie przechodzą)
        reasons: dict[str, int] = {}
        for why in orders.loc[~use, "exclusion"]:
            for r in why.split(", "):
                if r:
                    key = r.split(":")[0] if r.startswith("bez ceny") else "duplikat" if r.startswith("duplikat") else r
                    reasons[key] = reasons.get(key, 0) + 1
        bad = orders[use & ~orders["geo_precise"]] if use.any() else orders.iloc[0:0]
        found: dict[tuple, dict] = {}                           # kody bez dokładnej lokalizacji: czym zastąpiono i których zleceń dotyczą
        for side in ("start", "end"):
            for r in bad.itertuples():
                src = getattr(r, f"{side}_geo")
                if src in ("kraj", "prefiks"):
                    d = found.setdefault((getattr(r, f"{side}_country"), getattr(r, f"{side}_postal")),
                                         {"src": src, "ids": [], "city": getattr(r, f"{side}_city") or ""})
                    d["ids"].append(r.id)
        unlocated = [{"country": c, "postal": pc, "city": d["city"], "src": d["src"], "ids": list(dict.fromkeys(d["ids"]))}
                     for (c, pc), d in found.items()]
        aid = uuid.uuid4().hex
        with self._lock:
            self._analyses[aid] = {"fmt": name, "orders": orders, "use": use, "online": online, "searches": {}}
            while len(self._analyses) > MAX_ANALYSES:
                self._analyses.popitem(last=False)
        summary = {"total": len(orders), "used": int(use.sum()), "excluded": int((~use).sum()),
                   "reasons": sorted(({"reason": k, "count": n} for k, n in reasons.items()), key=lambda x: -x["count"]),
                   "estimated": int((orders["price_kind"] == "szacunek").sum()), "unlocated": unlocated,
                   "est_rules": [{"rule": r or "—", "count": int(n)} for r, n in orders.loc[orders["price_kind"] == "szacunek", "price_rule"].value_counts().items()],
                   "geo_missing": int(geo_stats.get("missing", 0)), "repriced": len(repriced), "fx_legacy": fx_legacy}
        return {"analysis_id": aid, "orders": frame_to_rows(orders.drop(columns=["start_geo", "end_geo"], errors="ignore")),
                "summary": summary, "repriced": frame_to_rows(pd.DataFrame(repriced)) if repriced else []}

    def _analysis(self, aid: str) -> dict:
        with self._lock:
            a = self._analyses.get(aid)
            if a is not None:
                self._analyses.move_to_end(aid)
        if a is None:
            raise AnalysisGone(aid)
        return a

    # ------------------------------------------------------------------ krok 3-5: warianty
    def search(self, aid: str, fmt: str | None = None, origin: dict | None = None, start_at: str | None = None,
               banned: list[str] | None = None, points: list[dict] | None = None, progress=None) -> dict:
        """Ranking wariantów LTL i wariantów z FTL po rzeczywistych trasach (jak zakładki 4 i 5 Symulatora w Streamlicie)."""
        a = self._analysis(aid)
        p = self.params(fmt or a["fmt"])
        orders, use = a["orders"], a["use"]
        opt_orders = orders[use].assign(price_eur=orders.loc[use, "price_used_eur"]).reset_index(drop=True)
        geocoder = Geocoder(online=a["online"])
        start_stop = None
        origin_note = ""
        if origin and origin.get("postal") and len(str(origin.get("country", ""))) == 2:
            c, pc = str(origin["country"]).upper(), str(origin["postal"]).strip()
            geocoder.prefetch([(c, pc)])
            lat, lon, src = geocoder.locate(c, pc)
            geocoder.save()
            start_stop = Stop(order_id="START", kind="S", country=c, postal=pc, city="", lat=float(lat), lon=float(lon))
            if src in ("kraj", "prefiks"):
                origin_note = (f"Nie udało się dokładnie zlokalizować kodu {c} {pc} - użyto "
                               f"{'środka kraju' if src == 'kraj' else 'przybliżenia z podobnych kodów'}, więc dojazd jest przybliżony.")
        # punkty dodatkowe (obowiązkowe) i własne ładunki zbierane w nich: jadą w każdym wariancie
        waypoints, own_orders, point_notes = build_extra_points(
            ({"country": r.get("country"), "postal": r.get("postal"), "desc": r.get("desc"), "ldm": r.get("ldm"), "weight": r.get("weight"),
              "price": r.get("price"), "date": r.get("date") or None, "drop_country": r.get("drop_country"),
              "drop_postal": r.get("drop_postal"), "drop_desc": r.get("drop_desc")} for r in (points or [])),
            lambda c, pc: (geocoder.prefetch([(c, pc)]), geocoder.locate(c, pc))[1], p.cargo)
        geocoder.save()
        waypoints = tuple(waypoints)
        forced_ids = tuple(own_orders["id"]) if len(own_orders) else ()
        if len(own_orders):
            opt_orders = pd.concat([opt_orders, own_orders.reindex(columns=opt_orders.columns)], ignore_index=True)
            self.store.save_pool(a["fmt"], opt_orders)                  # Kalkulator dodaje też własne ładunki do tras
        sched = dataclasses.replace(runtime.schedule_params(p.values, p.cost, datetime.fromisoformat(start_at) if start_at else None))
        time_ctx = TimeCtx(sched, order_windows(opt_orders, sched))
        banned_set = frozenset(banned or [])
        ftl_flag = is_ftl(opt_orders) & ~opt_orders["id"].isin(forced_ids)
        ftl_ids = set(opt_orders.loc[ftl_flag, "id"])
        opt = p.opt
        ltl_c, stats = find_best_combinations(opt_orders[~ftl_flag], p.cost,
                                              dataclasses.replace(opt, top_n=opt.top_n + len(banned_set)) if banned_set else opt,
                                              start_stop, waypoints, forced_ids, time_ctx)
        ltl_c = [c for c in ltl_c if "+".join(sorted(c.order_ids)) not in banned_set][:opt.top_n]
        ftl_c, ftl_stats = [], {"truncated": False}
        if ftl_ids:
            ftl_c, ftl_stats = find_best_combinations(opt_orders, p.cost, dataclasses.replace(opt, top_n=opt.top_n * 4 + len(banned_set),
                                                                                                allow_single=True),
                                                      start_stop, waypoints, forced_ids, time_ctx)
            ftl_c = [c for c in ftl_c if ftl_ids & set(c.order_ids) and "+".join(sorted(c.order_ids)) not in banned_set][:opt.top_n]
        get_route = make_route_fn(p.rcfg, ROUTE_CACHE)
        out = {}
        for kind, cands, st in (("ltl", ltl_c, stats), ("ftl", ftl_c, ftl_stats)):
            ranked, estimated, all_loss = self._rank(cands, p, time_ctx, get_route, progress)
            main = ranked[:p.top_n]
            out[kind] = {"variants": [self._variant_row(i, r, opt_orders) for i, r in enumerate(main, start=1)], "estimated": estimated,
                         "truncated": bool(st.get("truncated")), "all_loss": all_loss,
                         "more": [self._variant_row(i, r, opt_orders) for i, r in enumerate(ranked[p.top_n:], start=len(main) + 1)]}      # podgląd „bez szacunków”
            a["searches"][kind] = ranked
            a.setdefault("n_main", {})[kind] = len(main)
        a["search_params"] = (p, time_ctx)
        out["origin_note"] = origin_note
        out["point_notes"] = list(point_notes)
        out["own_orders"] = frame_to_rows(own_orders) if len(own_orders) else []
        out["forced"] = list(forced_ids)
        out["windows"] = bool(sched.enabled)
        out["n_ftl"] = int(len(ftl_ids))
        out["ftl_allowed"] = bool(p.fleet.allow_ftl)
        return out

    @staticmethod
    def _rank(cands: list, p: SimParams, time_ctx, get_route, progress) -> tuple[list[Ranked], bool, bool]:
        """(wszystkie sprawdzone warianty od najlepszego, czy szacunkowy, czy wszystkie są stratne). Stratnych nie pokazujemy, chyba że innych nie ma.
        Do tabeli idzie pierwsze ``top_n`` (domyślny ranking), reszta sprawdzonych służy tylko do podglądu „bez szacunków”."""
        if not cands:
            return [], False, False
        ranked = rank_by_real_routes(cands, p.cost, lambda v: get_route(v, []), len(cands), workers=4, progress=progress, sched=time_ctx)    # wszystkie sprawdzone na drogach
        estimated = ranked is None
        if estimated:                          # silnik tras niedostępny: ranking szacunkowy (linie proste)
            ranked = [Ranked(v, (r := route_for_variant(v, [], p.rcfg.truck, "none", "", p.rcfg.valhalla_url, p.rcfg.speed_kmh,
                                                        p.rcfg.opts)), evaluate_route(v, r, p.cost, time_ctx)) for v in cands]
        profitable = [r for r in ranked if r.ev["profit"] > 0]
        return (profitable or ranked), estimated, not profitable

    @staticmethod
    def _variant_row(rank: int, r: Ranked, orders: pd.DataFrame) -> dict:
        v, ev = r.variant, r.ev
        by_id = orders.set_index("id")
        ids = v.loading_order()                                  # zlecenia wariantu pokazujemy w kolejności załadunków
        clients = list(dict.fromkeys(str(by_id.at[i, "client"]) for i in ids if i in by_id.index and by_id.at[i, "client"]))
        est = [i for i in ids if i in by_id.index and by_id.at[i, "price_kind"] == "szacunek"]
        est_detail = [{"id": i, "price": by_id.at[i, "price_used_eur"], "rule": by_id.at[i, "price_rule"] if "price_rule" in by_id.columns else "",
                       "note": by_id.at[i, "price_note"]} for i in est]
        sch = ev.get("schedule")
        est_revenue = sum(float(e["price"]) for e in est_detail)
        return jsonable({
            "rank": rank, "key": "+".join(sorted(v.order_ids)), "order_ids": ids, "clients": clients, "estimated_ids": est,
            "estimated": est_detail, "estimated_revenue": est_revenue,
            "profit_firm": ev["profit"] - est_revenue if est_detail else None,          # zysk bez przychodu z cen szacunkowych (tylko gdy wariant ma szacunki)
            "profit": ev["profit"], "profit_per_day": ev["profit"] / max(ev["days"], 1), "revenue": ev["revenue"], "cost": ev["total"],
            "km": ev["total_km"], "empty_km": ev["empty_km"], "days": ev["days"], "ldm": v.peak_ldm, "weight_t": v.peak_weight_t,
            "eur_per_km": ev["revenue"] / ev["total_km"] if ev["total_km"] else 0.0,
            "schedule": schedule_text(sch), "feasible": bool(sch.feasible) if sch else True,
            "end": from_h(sch.end_h).strftime("%d.%m %H:%M") if sch else "",
            "crossings": crossing_text(ev["crossings"]),
            "stops": [{"kind": s.kind, "order_id": s.order_id, "country": s.country, "postal": s.postal, "city": s.city} for s in v.stops],
            "fuel": ev.get("fuel"), "tolls": ev.get("tolls"), "labor": ev.get("labor"),
        })

    def variant_map(self, aid: str, kind: str, key: str) -> dict:
        """Trasa wybranego wariantu do narysowania: odcinki (łamane), punkty i powód odcinków liczonych linią prostą."""
        a = self._analysis(aid)
        for r in a["searches"].get(kind, []):
            if "+".join(sorted(r.variant.order_ids)) == key:
                route = r.route
                return jsonable({
                    "stops": [{"kind": s.kind, "order_id": s.order_id, "lat": s.lat, "lon": s.lon, "country": s.country,
                               "postal": s.postal, "city": s.city} for s in r.variant.stops],
                    "legs": [[(float(la), float(lo)) for la, lo in leg.shape] for leg in route.legs],
                    "straight_legs": list(route.straight_legs), "error": route.error, "notes": route.notes})
        raise AnalysisGone(f"{kind}:{key}")

    def variant_ghosts(self, aid: str, kind: str, key: str, limit: int = 30) -> list[dict]:
        """Pozostałe warianty rankingu jako szare, uproszczone linie (jak w Symulatorze w Streamlicie). ``at`` = punkt, w którym
        linia najbardziej odbiega od wybranej trasy: tam stawiamy podpis z numerem wariantu."""
        a = self._analysis(aid)
        ranked = a["searches"].get(kind, [])
        sel = next((r for r in ranked if "+".join(sorted(r.variant.order_ids)) == key), None)
        if sel is None:
            raise AnalysisGone(f"{kind}:{key}")
        base = np.array([pt for leg in sel.route.legs for pt in leg.shape] or [(s.lat, s.lon) for s in sel.variant.stops], dtype=float)
        out = []
        n_main = a.get("n_main", {}).get(kind, len(ranked))               # szare linie tylko dla wariantów z głównej tabeli (nie dla dodatkowych z podglądu)
        for rank, r in enumerate(ranked[:n_main], start=1):
            if r is sel or len(out) >= limit:
                continue
            shape = getattr(r.route, "_ghost_shape", None)
            if shape is None:
                flat = [pt for leg in r.route.legs for pt in leg.shape]
                shape = r.route._ghost_shape = simplify_shape(flat, tol_m=300.0) if len(flat) > 1 else []
            if len(shape) < 2:
                continue
            pts = np.array(shape, dtype=float)
            d = haversine_km(pts[:, 0][:, None], pts[:, 1][:, None], base[:, 0][None, :], base[:, 1][None, :]).min(axis=1)
            at = pts[int(d.argmax())]
            out.append({"rank": rank, "ids": list(r.variant.order_ids), "shape": [(float(x), float(y)) for x, y in pts], "at": [float(at[0]), float(at[1])],
                        "max_dev_km": float(d.max())})
        return jsonable(out)

    def variant_orders(self, aid: str, order_ids: list[str]) -> list[dict]:
        """Wiersze zleceń wariantu (do tabeli szczegółów)."""
        orders = self._analysis(aid)["orders"]
        sel = orders[orders["id"].isin(set(order_ids))]
        sel = sel.set_index("id").loc[[i for i in order_ids if i in set(sel["id"])]].reset_index()
        return frame_to_rows(sel.drop(columns=["start_geo", "end_geo"], errors="ignore"))
