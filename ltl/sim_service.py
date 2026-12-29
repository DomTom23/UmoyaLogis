"""Usługa Symulatora dla API (React): ustawienia, wczytanie ofert, kwalifikacja zleceń i ranking wariantów.

Bez zależności od interfejsu (jak ``ws_service``);
tu ta logika jest wyjęta do wywołań, które może obsłużyć dowolny frontend. Stan analizy trzyma serwer (``analysis_id`` ->
tabela zleceń po kwalifikacji i ranking), a klient przysyła tylko identyfikator - wyniki ``search`` bierze z tej samej analizy.
"""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import os
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

import numpy as np
import pandas as pd

from . import validate
from . import runtime
from .cargo import CargoRules, over_std_reason
from .costs import CostParams, profit
from .duplicates import DupParams
from .eligibility import ALL_BODIES, DEFAULT_BODIES, FleetProfile, is_ftl
from .geo import ROAD_FACTOR, Geocoder, haversine_km, postal_candidates
from .ingest import UnreadableFile, append_orders, clean_edited, parse_sources_report, read_source
from .shapes import simplify_shape
from .optimizer import OptimizerParams, Stop, TimeCtx, Variant, find_best_combinations
from .ordertable import filter_orders
from .ownpoints import build_extra_points, build_owned_orders
from .pipeline import analyze_orders
from .parsers import COLUMNS, FX_COLUMNS, UID_COLUMN, reprice_foreign
from . import quality
from .pricing import DEFAULT_RULES, DIRECTION_LABELS, RULE_COLUMNS, ShortRule, frame_to_rules, rules_to_frame, split_reasons
from .ranking import Ranked, crossing_text, rank_by_real_routes, ranked_to_frame, schedule_text
from .route_edit import Via, apply_edit, evaluate_route, route_for_variant
from .routing import LRUCache
from .runtime import RouteConfig
from .sample import SAMPLE_TEXT
from .schedule import from_h, order_windows
from .settings import (COUNTRY_KEY, DEFAULT_FORMAT, FORMAT_KEYS, GLOBAL_KEYS, RULES_KEY, SETTING_KEYS, global_part, load_global, sanitize,
                       settings_ui)
from .storage import OUTCOMES, Store
from .variant_detail import order_table, step_labels, stop_table
from .variant_edit import build_variant, reorder_stops
from .ws_eval import make_route_fn
from .ws_service import geocoder as ws_geocoder, jsonable

ROUTE_CACHE = LRUCache(600)
MAX_MEMO = 16                                 # tyle ostatnich wyników wyszukiwania pamiętamy (pod odciskiem danych i ustawień)
MAX_AMEMO = 12                                # tyle ostatnich kwalifikacji zleceń pamiętamy pod odciskiem danych i ustawień (odświeżenie strony nie liczy ich od nowa)
MAX_ANALYSES = 16                     # tyle analiz (tabel po kwalifikacji z rankingami) pamięta serwer naraz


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
                    city_match=agg, date_windows=agg, chain=agg, var_radius_km=effective_var_radius(values),
                    twin_km=float(values.get("s_dtwin", 0.0)))
    fleet = FleetProfile(exclude_oversize=bool(values["s_oversize"]), exclude_deposit=bool(values["s_deposit"]), semi_trailer_only=bool(values["s_semi"]), accepted_bodies=tuple(values["s_bodies"]), adr=bool(values["s_adr"]),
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
    df = pd.DataFrame(rows).reindex(columns=COLUMNS + list(FX_COLUMNS) + [UID_COLUMN])      # kwota i waluta z oferty (do przeliczania po zmianie kursu) i stały identyfikator zlecenia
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


def assign_uids(df: pd.DataFrame) -> pd.DataFrame:
    """Nadaje stały identyfikator (``uid``) zleceniom, które go jeszcze nie mają: odcisk ich wartości z chwili wczytania (ten sam co w historii ofert),
    a przy ręcznie dodanych - losowy. Raz nadany nie zmienia się przy edycji wartości."""
    import uuid
    df = df.copy()
    if UID_COLUMN not in df.columns:
        df[UID_COLUMN] = None
    df[UID_COLUMN] = df[UID_COLUMN].astype(object)                  # pusta kolumna z reindex jest liczbowa (NaN) - tekstów w niej nie da się zapisać
    blank = df[UID_COLUMN].isna() | (df[UID_COLUMN].astype(str).str.strip() == "")
    for i in df.index[blank]:
        r = df.loc[i]
        df.at[i, UID_COLUMN] = "m" + uuid.uuid4().hex[:15] if str(r.get("source", "")) == "Ręcznie" else Store.order_uid(r)
    return df


def stop_label(s) -> str:
    """Podpis przystanku do dymka na mapie: start, punkt dodatkowy, powrót albo numer zlecenia z miejscem."""
    place = " ".join(x for x in (s.country, s.postal, s.city) if x)
    if s.kind == "S":
        return f"Start pojazdu {place}".strip()
    if s.kind == "W":
        return f"Punkt dodatkowy {s.order_id} {place}".strip()
    if s.kind == "R":
        return f"Powrót {place}".strip()
    return f"{s.order_id} {place}".strip()


def leg_info(stops: list, route) -> list[dict]:
    """Opis odcinków trasy (skąd, dokąd, km, godziny jazdy) - dymek po najechaniu na odcinek mapy, jak w Streamlicie."""
    return [{"from": stop_label(a), "from_kind": a.kind, "to": stop_label(b), "to_kind": b.kind, "km": round(float(leg.km)), "h": round(float(leg.hours), 1)}
            for a, b, leg in zip(stops, stops[1:], route.legs)]


def frame_to_rows(df: pd.DataFrame) -> list[dict]:
    return jsonable(df.astype(object).where(df.notna(), None).to_dict("records"))


def _checks_of(ids: list, by_id: pd.DataFrame, peak_ldm, peak_weight_t, cargo) -> list[dict]:
    """Co spedytor ma sprawdzić w wariancie: ``{"id", "code", "why"}``. Ładunek ponad zwykłą naczepę liczymy dla całego wariantu (szczyt zapełnienia,
    ``id`` puste), a ponadgabaryt i możliwe dodatkowe punkty - przy konkretnym zleceniu."""
    out = []
    big = over_std_reason(peak_ldm, peak_weight_t, cargo)
    if big:
        out.append({"id": "", "code": "over_std", "why": f"na naczepie maks. {big}"})
    for i in ids:
        if i not in by_id.index:
            continue
        for code in ("oversize", "extra_points", "needs", "bad_km", "tiny"):
            why = by_id.at[i, code] if code in by_id.columns else ""
            if isinstance(why, str) and why:
                out.append({"id": i, "code": code, "why": why})
    return out

def _route_days(ev: dict) -> float:
    """Dni, przez które pojazd jest na trasie (``evaluate_route``): przy oknach czasowych także dni czekania, za które naliczamy koszt."""
    return ev.get("route_days", ev["days"])


# rozbicie powodu „bez ceny” w podsumowaniu: (nazwa, początek powodu w kolumnie ``exclusion``); ostatni = pozostałe
NO_PRICE_PARTS = (("FTL bez ceny", "bez ceny: FTL"), ("szacunek ponad limit kosztów", "bez ceny: szacunek"), ("szacunek poniżej minimum reguły", "bez ceny: Reguła"),
                  ("bez ceny i bez reguły szacunku", "bez ceny"))


class SimService:
    def __init__(self, store: Store, valhalla_url: str | None = None):
        self.store = store
        self.valhalla_url = valhalla_url
        self._analyses: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        self._memo: OrderedDict[str, dict] = OrderedDict()           # wyniki wyszukiwania pod odciskiem danych: to samo wyszukiwanie po odświeżeniu strony albo poprawce nazwy klienta nie liczy się drugi raz
        self._amemo: OrderedDict[str, dict] = OrderedDict()          # kwalifikacje zleceń (analyze) pod odciskiem danych, ustawień i ręcznych współrzędnych: odświeżenie strony nie ustala kodów od nowa
        self._progress: OrderedDict[str, dict] = OrderedDict()      # postęp długich obliczeń (ustalanie położenia, trasy po drogach) - przeglądarka go odpytuje

    # kolumny zleceń, które NIE wpływają na wyszukiwanie (tylko na opisy w tabelach): ich zmiana nie unieważnia wyniku
    SEARCH_NEUTRAL = ("prefer", "client", "uid", "description", "vehicles", "body", "extras", "defaults_used", "status", "dup_also", "quality_note", "oversize", "over_std", "extra_points", "needs", "needs_dup", "bad_km", "tiny", "expired", "price_note", "price_rule", "source")

    def _search_key(self, p: SimParams, opt_orders: pd.DataFrame, start, waypoints, forced, fixed, banned, manual, end, sched) -> str:
        """Odcisk wszystkiego, od czego zależy ranking: ustawienia, dane zleceń (bez opisów), start, punkty dodatkowe, obowiązkowe i zafixowane zlecenia, usunięte warianty,
        ręczne warianty, powrót i harmonogram."""
        cols = [c for c in opt_orders.columns if c not in self.SEARCH_NEUTRAL]
        frame = hashlib.sha1(pd.util.hash_pandas_object(opt_orders[cols].astype(str), index=True).values.tobytes()).hexdigest()
        extra = json.dumps([p.values, repr(start), repr(tuple(waypoints)), list(forced), list(fixed), sorted(banned),
                            sorted((m.get("kind"), sorted(m.get("ids") or []), [(x.get("kind"), x.get("order_id")) for x in (m.get("stops") or []) if isinstance(x, dict)])
                                   for m in (manual or []) if isinstance(m, dict)), repr(end), repr(sched)],
                           sort_keys=True, default=str)
        return hashlib.sha1((frame + extra).encode()).hexdigest()

    @staticmethod
    def today() -> date:
        """Dzisiejsza data; testy mają oferty z ustalonymi datami, więc ustawiają ją zmienną ``LTL_TODAY`` (rrrr-mm-dd)."""
        return date.fromisoformat(os.environ["LTL_TODAY"]) if os.environ.get("LTL_TODAY") else date.today()

    @staticmethod
    def _analysis_key(name: str, p: SimParams, df: pd.DataFrame, online: bool, geocoder) -> str:
        """Odcisk wszystkiego, od czego zależy kwalifikacja zleceń: dane (po przeliczeniu walut i usunięciach), ustawienia, reguły cen, tryb online, ręcznie wpisane
        współrzędne kodów i data podmiany lokalnej bazy kodów. Dzięki temu to samo wczytanie (odświeżenie strony, druga karta) nie ustala położenia kodów od nowa."""
        frame = hashlib.sha1(pd.util.hash_pandas_object(df.astype(str), index=True).values.tobytes()).hexdigest()
        manual = sorted((k, tuple(v[:2])) for k, v in getattr(geocoder, "_cache", {}).items() if isinstance(v, (list, tuple)) and len(v) > 2 and v[2] == "m")
        try:
            db_stamp = geocoder.db.path.stat().st_mtime_ns
        except (AttributeError, OSError):
            db_stamp = None
        extra = json.dumps([name, bool(online), p.values, repr(p.rules), manual, db_stamp, SimService.today() if p.values.get("s_expired") else None], sort_keys=True, default=str)
        return hashlib.sha1((frame + extra).encode()).hexdigest()

    # ------------------------------------------------------------------ postęp długich obliczeń (jak paski postępu w Streamlicie)
    def progress_cb(self, pid: str | None, phase: str):
        """Funkcja ``(zrobione, razem)`` zapisująca postęp pod identyfikatorem ``pid`` (nadaje go przeglądarka); bez ``pid`` - brak."""
        if not pid:
            return None
        pid = str(pid)[:64]

        def cb(done: int, total: int) -> None:
            with self._lock:
                self._progress[pid] = {"phase": phase, "done": int(done), "total": int(total)}
                self._progress.move_to_end(pid)
                while len(self._progress) > 100:
                    self._progress.popitem(last=False)
        return cb

    def progress(self, pid: str) -> dict:
        with self._lock:
            return dict(self._progress.get(str(pid)[:64], {}))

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

    def apply_seed(self, fmt: str | None, seed: dict) -> dict:
        """Stan roboczy Symulatora z wariantu przekazanego z Kalkulatora (``WorkspaceService.simulator_seed``): zlecenia posiadane, punkty dodatkowe, miejsce powrotu,
        data wyjazdu i punkt startowy. Wczytane oferty zostają; te z nich, które są tym samym zleceniem co zlecenie posiadane (te same kraje i kody załadunku i rozładunku),
        trafiają do „Usuniętych z wyszukiwania” (nie zdublują przychodu). Przypięte, ręczne warianty i punkty pośrednie z poprzedniej pracy są czyszczone."""
        name = self.format_name(fmt)
        state = dict(self.get_workspace(name) or {})
        sq = lambda s: "".join(ch for ch in str(s or "").upper() if ch.isalnum())
        owned = seed.get("owned") or []
        mine = {(str(r["country"]).upper(), sq(r["postal"]), str(r.get("drop_country") or r["country"]).upper(), sq(r["drop_postal"])) for r in owned}
        same = [o["id"] for o in state.get("base") or []
                if (str(o.get("start_country") or "").upper(), sq(o.get("start_postal")), str(o.get("end_country") or "").upper(), sq(o.get("end_postal"))) in mine]
        state.update(owned=owned, points=seed.get("points") or [], returnTo=seed.get("return_to"), startManual=bool(seed.get("start_at")), startAt=seed.get("start_at") or "",
                     fixed=[], fixedApplied=[], checked=[], manual=[], vias={}, banned=[], removed=sorted(set(state.get("removed") or []) | set(same)), fromCalculator=seed.get("info"))
        state.pop("rev", None)
        rev = self.save_workspace(name, state)
        o = seed.get("origin") or {}
        self.save_settings(name, {"origin_country": str(o.get("country") or "PL").upper()[:2], "origin_postal": str(o.get("postal") or "")})
        return {"format": name, "rev": rev, "hidden": same, "n_base": len(state.get("base") or []), "info": seed.get("info")}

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
        h = filter_orders(self.store.query_history(limit=int(f.get("limit") or 3000), with_uid=True, **flt), from_codes=f.get("from_codes") or "",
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
        changes = [{**c, "realized_price_eur": validate.number(c.get("realized_price_eur"), "Cena zrealizowana", validate.MAX_EUR)} for c in changes]
        df = pd.DataFrame(changes, columns=["id", "realized_price_eur", "outcome", "note"])
        df["realized_price_eur"] = pd.to_numeric(df["realized_price_eur"], errors="coerce")
        df["outcome"] = df["outcome"].where(df["outcome"].isin(OUTCOMES), "")
        return self.store.update_history(df)

    # ------------------------------------------------------------------ współrzędne podane ręcznie
    def set_manual_coords(self, codes: list[dict]) -> dict:
        geos, saved, errors = (ws_geocoder(False), ws_geocoder(True)), 0, []       # te same co w Kalkulatorze: inaczej ich pamięć nadpisałaby wpis
        for c in codes:
            try:
                for geo in geos:
                    geo.set_manual(str(c["country"]), str(c["postal"]), float(c["lat"]), float(c["lon"]))
                saved += 1
            except (ValueError, KeyError, TypeError) as e:
                errors.append(f"{c.get('country', '?')} {c.get('postal', '')}: {e}")
        return {"saved": saved, "errors": errors}

    def apply_corrections(self, df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
        """Jedna baza zleceń: oferta, którą ktoś już poprawił (w historii jest ``edited_at``), wraca z poprawionymi wartościami zamiast surowych z giełdy.
        Rozpoznajemy ją po ``uid`` = odcisk pierwotnej oferty. Zmiana daty unieważnia okno godzinowe z oferty."""
        if df.empty or UID_COLUMN not in df.columns:
            return df, 0
        fixes = self.store.history_corrections(list(df[UID_COLUMN].astype(str)))
        if not fixes:
            return df, 0
        df, n = df.copy(), 0
        for i in df.index:
            fix = fixes.get(str(df.at[i, UID_COLUMN]))
            if not fix:
                continue
            for col, val in fix.items():
                if col in ("load_date", "unload_date"):
                    val = None if val is None else pd.Timestamp(val).date()
                if col in ("weight_t", "ldm", "distance_km", "price_eur") and val is None:
                    val = float("nan")
                if col in ("load_date", "unload_date") and df.at[i, col] != val:
                    for w in (("load_from", "load_to") if col == "load_date" else ("unload_from", "unload_to")):
                        if w in df.columns:
                            df.at[i, w] = pd.NaT
                df.at[i, col] = val
            df.at[i, "defaults_used"] = (str(df.at[i, "defaults_used"] or "") + "; " if df.at[i, "defaults_used"] else "") + "poprawione ręcznie w bazie zleceń"
            n += 1
        return df, n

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
        df = assign_uids(df) if not df.empty else df
        recorded = self.store.record_offers(df) if keep_history and not df.empty else None
        df, n_corrected = self.apply_corrections(df)                       # ta sama oferta poprawiona wcześniej ręcznie wraca z poprawionymi wartościami
        note = ""
        if current:                              # „Dopisz do wczytanych”: nowe oferty łączymy z bieżącą tabelą (razem z poprawkami)
            base = clean_edited(rows_to_frame(current), p.cargo.max_ldm, p.cargo.max_weight_t)
            df, stat = append_orders(base, df)
            note = (f"Dopisano {stat['added']} nowych zleceń do {len(base)} wcześniejszych"
                    + (f" (pominięto {stat['duplicates']} powtórzeń)" if stat["duplicates"] else "") + f". Razem {len(df)}.")
        texts = [{"name": n, "text": t} for n, t in named if isinstance(t, str) and t.strip()]
        if n_corrected:
            note = (note + " " if note else "") + f"{n_corrected} {'oferta wróciła' if n_corrected == 1 else 'ofert wróciło'} z poprawionymi wcześniej wartościami (baza zleceń)."
        return {"orders": frame_to_rows(df), "report": report, "errors": errors, "recorded": recorded, "empty": "", "note": note,
                "sources": texts, "reparsable": all(isinstance(t, str) for _, t in named), "fx": {"pln": v["s_pln"], "gbp": v["s_gbp"], "chf": v["s_chf"]}}

    # ------------------------------------------------------------------ krok 2: kwalifikacja zleceń
    def analyze(self, fmt: str | None, rows: list[dict], online: bool = True, removed: list[str] | None = None, progress_id: str | None = None,
                fresh: bool = False, prefer: list[str] | None = None) -> dict:
        """Ceny (z oferty / szacunkowe), kwalifikacja do zestawu, duplikaty, położenie i dystans. Wynik pamięta serwer.

        ``prefer`` = numery zleceń ze statusem „Sprawdzone” albo „Fix”: przy duplikacie zostaje właśnie ono (przed ofertą z Timocom), ale nigdy zamiast żywej oferty wykluczonej z innego powodu.
        Te same dane i ustawienia (np. po odświeżeniu strony) nie są kwalifikowane od nowa: serwer oddaje zapamiętany wynik pod nowym ``analysis_id``
        (ranking z ``search`` też jest wtedy z pamięci). ``fresh`` = policz od nowa (przycisk „Ponów ustalanie położenia”, gdy usługi kodów znów działają)."""
        name = self.format_name(fmt)
        p = self.params(name)
        frame = rows_to_frame(rows) if rows else pd.DataFrame(columns=COLUMNS)
        # ceny w PLN/GBP/CHF zawsze po bieżących kursach (zmiana kursu przelicza oferty bez ponownego wczytania); poprawione ręcznie zostają
        v = p.values
        frame, repriced, fx_legacy = reprice_foreign(frame, v["s_pln"], v["s_gbp"], v["s_chf"])
        df = sanitize_orders(clean_edited(frame, p.cargo.max_ldm, p.cargo.max_weight_t)) if rows else frame
        had_uid = set(df.loc[df[UID_COLUMN].notna() & (df[UID_COLUMN].astype(str) != ""), "id"]) if rows and UID_COLUMN in df.columns else set()
        if rows and not df.empty:
            df = assign_uids(df)
        if removed:
            df = df[~df["id"].isin(set(removed))].reset_index(drop=True)
        if prefer and not df.empty:                                  # zlecenia ze statusem „Sprawdzone” / „Fix”: przy duplikacie zostaje to zlecenie (``pipeline.dup_priority``)
            df = df.assign(prefer=df["id"].isin({str(i) for i in prefer}))
        if df.empty:
            return {"analysis_id": None, "orders": [], "summary": {"total": 0, "used": 0, "excluded": 0, "reasons": [], "estimated": 0,
                                                                    "unlocated": []}}
        def per_call() -> dict:                                     # pola zależne od przesłanych wierszy (nie od wyniku kwalifikacji): przeliczone kursy i nowo nadane uid
            return {"repriced": frame_to_rows(pd.DataFrame(repriced)) if repriced else [],
                    "new_uids": {str(i): u for i, u in zip(df["id"], df[UID_COLUMN]) if i not in had_uid}}      # uid nadane przy tej analizie (front zapisuje je w stanie roboczym)

        geocoder = Geocoder(online=online)
        akey = self._analysis_key(name, p, df, online, geocoder)
        with self._lock:
            hit = None if fresh else self._amemo.get(akey)
            if hit:
                self._amemo.move_to_end(akey)
        if hit:                                                     # te same dane: kwalifikacja z pamięci, nowy numer analizy (każda karta ma własny stan wyszukiwania)
            aid = uuid.uuid4().hex
            with self._lock:
                self._analyses[aid] = {"fmt": name, "orders": hit["orders"], "use": hit["use"], "online": online, "searches": {}}
                while len(self._analyses) > MAX_ANALYSES:
                    self._analyses.popitem(last=False)
            self.store.save_pool(name, hit["orders"][hit["use"]].assign(price_eur=hit["orders"].loc[hit["use"], "price_used_eur"]))      # pula Kalkulatora = ostatnia analiza
            return {**hit["out"], "analysis_id": aid, **per_call(), "summary": {**hit["out"]["summary"], "repriced": len(repriced), "fx_legacy": fx_legacy}}
        orders, use, geo_stats = analyze_orders(df, p.rules, p.use_est, p.fleet, p.dup, p.cost, p.est_ratio, geocoder, short=p.short,
                                                cargo=p.cargo, min_offer_eur=p.min_offer_eur, today=self.today() if p.values.get("s_expired") else None, progress=self.progress_cb(progress_id, "geo"))
        opt_orders = orders[use].assign(price_eur=orders.loc[use, "price_used_eur"])
        self.store.save_pool(name, opt_orders)                   # Kalkulator dodaje stąd zlecenia do tras; pula to zawsze ostatnia analiza (także pusta,
                                                                  # inaczej w Kalkulatorze zostawały zlecenia, które po zmianie ustawień już nie przechodzą)
        reasons: dict[str, int] = {}
        parts: dict[str, tuple[str, int]] = {}                  # „bez ceny” to cztery różne sytuacje - każda wymaga czegoś innego
        for why in orders.loc[~use, "exclusion"]:
            for r in split_reasons(why):
                key = r.split(":")[0] if r.startswith("bez ceny") else "duplikat" if r.startswith("duplikat") else \
                    r.split(" (")[0] if r.startswith(("pojazd bez", "wymaga chłodni", "data załadunku", "ponadgabaryt")) else r      # bez szczegółów pojedynczej oferty
                reasons[key] = reasons.get(key, 0) + 1
                if key == "bez ceny":
                    label, match = next((x for x in NO_PRICE_PARTS if r.startswith(x[1])), NO_PRICE_PARTS[-1])
                    parts[label] = (match, parts.get(label, (match, 0))[1] + 1)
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
        n_past = sum(1 for r in orders[["load_to", "load_date"]].to_dict("records") if (d := quality.expired_day(r)) and d < self.today())
        summary = {"total": len(orders), "used": int(use.sum()), "excluded": int((~use).sum()),
                   "reasons": sorted(({"reason": k, "count": n} for k, n in reasons.items()), key=lambda x: -x["count"]),
                   "estimated": int((orders["price_kind"] == "szacunek").sum()), "unlocated": unlocated,
                   "est_rules": [{"rule": r or "—", "count": int(n)} for r, n in orders.loc[orders["price_kind"] == "szacunek", "price_rule"].value_counts().items()],
                   "no_price": [{"label": k, "match": m, "count": n} for k, (m, n) in sorted(parts.items(), key=lambda x: -x[1][1])],
                   "archival": n_past if p.values.get("s_expired") and n_past * 2 > len(orders) else 0,
                   "geo_missing": int(geo_stats.get("missing", 0)), "repriced": len(repriced), "fx_legacy": fx_legacy}
        out = {"analysis_id": aid, "orders": frame_to_rows(orders.drop(columns=["start_geo", "end_geo"], errors="ignore")), "summary": summary, **per_call()}
        with self._lock:
            self._amemo[akey] = {"orders": orders, "use": use, "out": out}
            self._amemo.move_to_end(akey)
            while len(self._amemo) > MAX_AMEMO:
                self._amemo.popitem(last=False)
        return out

    def _analysis(self, aid: str, searched: bool = False) -> dict:
        """Analiza pod numerem ``aid``; z ``searched`` także wymaga, żeby dla niej było już wykonane wyszukiwanie (inaczej 410: przeglądarka ponowi je
        - np. po odświeżeniu strony nowy numer analizy z pamięci serwera nie ma jeszcze rankingu, zanim przyjdzie ``search``)."""
        with self._lock:
            a = self._analyses.get(aid)
            if a is not None:
                self._analyses.move_to_end(aid)
        if a is None or (searched and "ctx" not in a):
            raise AnalysisGone(aid)
        return a

    # ------------------------------------------------------------------ krok 3-5: warianty
    def search(self, aid: str, fmt: str | None = None, origin: dict | None = None, start_at: str | None = None,
               banned: list[str] | None = None, points: list[dict] | None = None, progress=None, progress_id: str | None = None,
               owned: list[dict] | None = None, fixed: list[str] | None = None, manual: list[dict] | None = None, end: dict | None = None) -> dict:
        """Ranking wariantów LTL i wariantów z FTL po rzeczywistych trasach (jak zakładki 4 i 5 Symulatora w Streamlicie).

        ``owned`` = zlecenia posiadane (obowiązkowe w każdym wariancie), ``fixed`` = przypięte zlecenia (obowiązkowe, dopóki ich nie odepniesz;
        w rankingu LTL tylko te z tabeli LTL), ``manual`` = ręcznie zmienione warianty ``{"kind", "ids"}`` - biorą udział w rankingu na równi
        z pozostałymi i zostają widoczne także poza pierwszymi ``top_n`` i gdy są stratne. ``end`` = ``{"country", "postal"}`` miejsca powrotu (trasa powrotna):
        po ostatnim rozładunku pojazd wraca pusty w to miejsce, a ten odcinek jest w kosztach i zysku każdego wariantu."""
        a = self._analysis(aid)
        progress = progress or self.progress_cb(progress_id, "routes")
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
        geo = lambda c, pc: (geocoder.prefetch([(c, pc)]), geocoder.locate(c, pc))[1]
        end_stop, end_note = None, ""
        if end and str(end.get("postal", "")).strip() and len(str(end.get("country", ""))) == 2:
            ec, epc = str(end["country"]).upper(), str(end["postal"]).strip()
            elat, elon, esrc = geo(ec, epc)
            end_stop = Stop(order_id="RETURN", kind="R", country=ec, postal=epc, city="", lat=float(elat), lon=float(elon))
            if esrc in ("kraj", "prefiks"):
                end_note = (f"Nie udało się dokładnie zlokalizować miejsca powrotu {ec} {epc} - użyto "
                            f"{'środka kraju' if esrc == 'kraj' else 'przybliżenia z podobnych kodów'}, więc powrót jest przybliżony.")
        # punkty dodatkowe (obowiązkowe) i własne ładunki zbierane w nich: jadą w każdym wariancie
        waypoints, own_orders, point_notes = build_extra_points(
            ({"country": r.get("country"), "postal": r.get("postal"), "desc": r.get("desc"), "ldm": r.get("ldm"), "weight": r.get("weight"),
              "price": r.get("price"), "date": r.get("date") or None, "drop_country": r.get("drop_country"),
              "drop_postal": r.get("drop_postal"), "drop_desc": r.get("drop_desc")} for r in (points or [])), geo, p.cargo)
        # punkty posiadane: zlecenia, które już mamy - też obowiązkowe w każdym wariancie
        owned_orders, owned_notes = build_owned_orders(
            ({"client": r.get("client"), "country": r.get("country"), "postal": r.get("postal"), "city": r.get("city"),
              "drop_country": r.get("drop_country"), "drop_postal": r.get("drop_postal"), "drop_city": r.get("drop_city"),
              "ldm": r.get("ldm"), "weight": r.get("weight"), "price": r.get("price"), "date": r.get("date") or None,
              "unload_date": r.get("unload_date") or None} for r in (owned or [])), geo, p.cargo)
        geocoder.save()
        point_notes = list(point_notes) + list(owned_notes)
        if len(owned_orders):
            own_orders = pd.concat([own_orders, owned_orders], ignore_index=True) if len(own_orders) else owned_orders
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
        ltl_ids = set(opt_orders.loc[~ftl_flag, "id"])
        # przypięte zlecenia są obowiązkowe jak własne ładunki - w wyszukiwaniu LTL tylko te, które są w tej tabeli (FTL ma osobną)
        have = set(opt_orders["id"])
        fixed_applied = tuple(sorted(i for i in set(fixed or []) if i in have and i not in forced_ids))
        opt = p.opt
        memo_key = self._search_key(p, opt_orders, start_stop, waypoints, forced_ids, fixed_applied, banned_set, manual, end_stop, sched)
        with self._lock:
            hit = self._memo.get(memo_key)
            if hit:
                self._memo.move_to_end(memo_key)
        if hit:                                  # identyczne dane i ustawienia: wynik z pamięci (listy kopiujemy, bo edycja wariantu zmienia je w miejscu)
            a["ctx"] = {**hit["ctx"], "orders": opt_orders}
            a["searches"] = {k: list(v) for k, v in hit["searches"].items()}
            a["n_main"], a["rank_meta"], a["manual_keys"] = dict(hit["n_main"]), {k: dict(v) for k, v in hit["rank_meta"].items()}, {k: set(v) for k, v in hit["manual_keys"].items()}
            a["search_params"] = (p, time_ctx)
            out = {kind: self.ranking_out(a, kind) for kind in ("ltl", "ftl")}
            return self._search_out(out, origin_note, end_note, end_stop, point_notes, own_orders, forced_ids, fixed_applied, sched, ftl_ids, orders, p)
        opt_ltl = dataclasses.replace(opt, top_n=opt.top_n + len(banned_set)) if banned_set else opt
        if end_stop is not None:                  # trasa z powrotem: także pojedyncze zlecenie bywa lepsze niż pusty przejazd
            opt_ltl = dataclasses.replace(opt_ltl, allow_single=True)
        ltl_c, stats = find_best_combinations(opt_orders[~ftl_flag], p.cost, opt_ltl,
                                              start_stop, waypoints, forced_ids + tuple(i for i in fixed_applied if i in ltl_ids), time_ctx, end_stop)
        ltl_c = [c for c in ltl_c if "+".join(sorted(c.order_ids)) not in banned_set][:opt.top_n]
        ftl_c, ftl_stats = [], {"truncated": False}
        if ftl_ids:
            ftl_c, ftl_stats = find_best_combinations(opt_orders, p.cost, dataclasses.replace(opt, top_n=opt.top_n * 4 + len(banned_set),
                                                                                                allow_single=True),
                                                      start_stop, waypoints, forced_ids + fixed_applied, time_ctx, end_stop)
            ftl_c = [c for c in ftl_c if ftl_ids & set(c.order_ids) and "+".join(sorted(c.order_ids)) not in banned_set][:opt.top_n]
        get_route = make_route_fn(p.rcfg, ROUTE_CACHE)
        ctx = {"p": p, "time_ctx": time_ctx, "orders": opt_orders, "start": start_stop, "waypoints": waypoints, "forced": forced_ids,
               "route": get_route, "banned": banned_set, "end": end_stop}
        a["ctx"] = ctx
        empty = None                              # punkt odniesienia trasy z powrotem: ten sam przejazd bez żadnego zlecenia
        if start_stop is not None and end_stop is not None and not forced_ids and not fixed_applied:
            empty = self._empty_run(p, time_ctx, get_route, [start_stop, *waypoints, end_stop])
        out = {}
        for kind, cands, st in (("ltl", ltl_c, stats), ("ftl", ftl_c, ftl_stats)):
            manual_rows = [m for m in (manual or []) if isinstance(m, dict) and m.get("kind") == kind and m.get("ids")]
            manual_ids = [list(m["ids"]) for m in manual_rows]
            cands_run = list(cands)
            for m in manual_rows:                               # ręcznie zmienione warianty biorą udział w rankingu na równi z pozostałymi
                ids = list(m["ids"])
                mkey = "+".join(sorted(ids))
                if mkey in banned_set:
                    continue
                at = next((n for n, c in enumerate(cands_run) if "+".join(sorted(c.order_ids)) == mkey), None)
                custom = m.get("stops") or []                    # kolejność przystanków ułożona przeciąganiem w „Przebiegu krok po kroku”
                if at is not None and not custom:
                    continue
                if at is None:
                    mv, _why = build_variant(opt_orders, ids, p.cost, p.opt, start_stop, waypoints, forced_ids, time_ctx, end_stop)
                    if mv is None:
                        continue
                    cands_run.append(mv)
                    at = len(cands_run) - 1
                if custom:
                    ordered, _why = reorder_stops(cands_run[at], custom, opt_orders, p.opt.max_ldm, p.opt.max_weight_t)
                    if ordered is not None:
                        cands_run[at] = ordered
            manual_keys = {"+".join(sorted(ids)) for ids in manual_ids}
            a.setdefault("manual_keys", {})[kind] = manual_keys
            ranked, estimated, all_loss, n_main, n_hidden = self._rank(cands_run, p, time_ctx, get_route, progress, manual_keys,
                                                                 -empty["cost"] if empty else 0.0)
            a["searches"][kind] = ranked
            a.setdefault("n_main", {})[kind] = n_main
            a.setdefault("rank_meta", {})[kind] = {"estimated": estimated, "truncated": bool(st.get("truncated")), "all_loss": all_loss,
                                                   "n_hidden": n_hidden, "checked": len(cands_run), "empty": empty,
                                                   "stats": {k: st.get(k) for k in ("evaluated", "candidates", "eligible")}}
            out[kind] = self.ranking_out(a, kind)
        a["search_params"] = (p, time_ctx)
        clean = all(not meta.get("estimated") for meta in a["rank_meta"].values()) and all(
            r.route.has_real and not r.route.straight_legs for ranked in a["searches"].values() for r in ranked)
        if clean:                                # wyniku z awarii serwera tras (linie proste, ranking szacunkowy) nie pamiętamy: następne wyszukiwanie ma spróbować od nowa
            with self._lock:
                self._memo[memo_key] = {"ctx": {k: v for k, v in ctx.items() if k != "orders"}, "searches": {k: list(v) for k, v in a["searches"].items()},
                                        "n_main": dict(a["n_main"]), "rank_meta": {k: dict(v) for k, v in a["rank_meta"].items()},
                                        "manual_keys": {k: set(v) for k, v in a["manual_keys"].items()}}
                while len(self._memo) > MAX_MEMO:
                    self._memo.popitem(last=False)
        return self._search_out(out, origin_note, end_note, end_stop, point_notes, own_orders, forced_ids, fixed_applied, sched, ftl_ids, orders, p)

    @staticmethod
    def _search_out(out: dict, origin_note, end_note, end_stop, point_notes, own_orders, forced_ids, fixed_applied, sched, ftl_ids, orders, p) -> dict:
        """Pola odpowiedzi wyszukiwania poza samymi rankingami (komunikaty, zlecenia własne, liczniki FTL, limity)."""
        out["origin_note"] = origin_note
        out["end_note"] = end_note
        out["returns"] = end_stop is not None
        out["point_notes"] = list(point_notes)
        out["own_orders"] = frame_to_rows(own_orders) if len(own_orders) else []
        out["forced"] = list(forced_ids)
        out["fixed_applied"] = list(fixed_applied)
        out["windows"] = bool(sched.enabled)
        out["n_ftl"] = int(len(ftl_ids))
        lt = orders["load_type"] if "load_type" in orders.columns else pd.Series([""] * len(orders))
        out["n_ftl_all"] = int((lt == "FTL").sum())                                              # oferty FTL w tabeli (także te, które nie weszły do wyszukiwania)
        out["n_ftl_noprice"] = int(((lt == "FTL") & (orders["price_kind"] == "brak")).sum())      # FTL bez ceny: szacunki ich nie dotyczą, więc są pomijane
        out["ftl_allowed"] = bool(p.fleet.allow_ftl)
        out["max_orders"] = int(p.opt.hard_cap_orders)
        out["max_ldm"], out["max_t"] = float(p.cargo.max_ldm), float(p.cargo.max_weight_t)
        return out

    def ranking_out(self, a: dict, kind: str) -> dict:
        """Ranking jednego rodzaju (``ltl`` / ``ftl``) w postaci JSON: tabela główna (``variants``) i reszta sprawdzonych na drogach (``more``)."""
        ranked, n_main = a["searches"].get(kind, []), a.get("n_main", {}).get(kind, 0)
        meta, manual_keys = a.get("rank_meta", {}).get(kind, {}), a.get("manual_keys", {}).get(kind, set())
        orders = a["ctx"]["orders"]
        cargo = a["ctx"]["p"].cargo
        row = lambda i, r: self._variant_row(i, r, orders, cargo, "+".join(sorted(r.variant.order_ids)) in manual_keys)
        return {"variants": [row(i, r) for i, r in enumerate(ranked[:n_main], start=1)], "estimated": meta.get("estimated", False),
                "truncated": meta.get("truncated", False), "all_loss": meta.get("all_loss", False), "n_hidden": meta.get("n_hidden", 0),
                "checked": meta.get("checked", 0), "stats": meta.get("stats", {}), "empty_run": meta.get("empty"),
                "more": [row(i, r) for i, r in enumerate(ranked[n_main:], start=n_main + 1)]}      # podgląd „bez szacunków”

    @staticmethod
    def _empty_run(p: SimParams, time_ctx, get_route, stops: list) -> dict:
        """Koszt przejazdu bez zleceń (start -> punkty obowiązkowe -> powrót): wariant ze stratą mniejszą niż ten koszt i tak się opłaca."""
        v = Variant([], stops, 0.0, {}, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        route = get_route(v, [])
        if not route.has_real:
            route = route_for_variant(v, [], p.rcfg.truck, "none", "", p.rcfg.valhalla_url, p.rcfg.speed_kmh, p.rcfg.opts)
        ev = evaluate_route(v, route, p.cost, time_ctx)
        return jsonable({"cost": ev["total"], "km": ev["total_km"], "days": _route_days(ev)})

    @staticmethod
    def _rank(cands: list, p: SimParams, time_ctx, get_route, progress, manual_keys: set | frozenset = frozenset(), floor: float = 0.0
              ) -> tuple[list[Ranked], bool, bool, int, int]:
        """(wszystkie sprawdzone warianty: najpierw tabela główna, potem reszta; czy szacunkowy; czy wszystkie stratne; ile w tabeli głównej; ile stratnych ukryto).
        Stratny = zysk nie większy niż ``floor`` (0, a przy trasie z powrotem minus koszt pustego przejazdu). Stratnych nie pokazujemy, chyba że innych nie ma - poza ręcznie zmienionymi (``manual_keys``), które zostają widoczne zawsze i także poza
        pierwszymi ``top_n``. Do tabeli idzie pierwsze ``top_n`` (domyślny ranking), reszta sprawdzonych służy tylko do podglądu „bez szacunków”."""
        if not cands:
            return [], False, False, 0, 0
        ranked = rank_by_real_routes(cands, p.cost, lambda v: get_route(v, []), len(cands), workers=4, progress=progress, sched=time_ctx)    # wszystkie sprawdzone na drogach
        estimated = ranked is None
        if estimated:                          # silnik tras niedostępny: ranking szacunkowy (linie proste)
            ranked = [Ranked(v, (r := route_for_variant(v, [], p.rcfg.truck, "none", "", p.rcfg.valhalla_url, p.rcfg.speed_kmh,
                                                        p.rcfg.opts)), evaluate_route(v, r, p.cost, time_ctx)) for v in cands]
        is_manual = lambda r: "+".join(sorted(r.variant.order_ids)) in manual_keys
        profitable = [r for r in ranked if r.ev["profit"] > floor or is_manual(r)]
        n_hidden = len(ranked[:p.top_n]) - sum(r.ev["profit"] > floor or is_manual(r) for r in ranked[:p.top_n])
        pool = profitable or ranked
        main = pool[:p.top_n] + [r for r in pool[p.top_n:] if is_manual(r)]
        rest = [r for r in pool[p.top_n:] if not is_manual(r)]
        return main + rest, estimated, not profitable, len(main), n_hidden if profitable else 0

    @staticmethod
    def _variant_row(rank: int, r: Ranked, orders: pd.DataFrame, cargo: CargoRules, manual: bool = False) -> dict:
        v, ev = r.variant, r.ev
        by_id = orders.set_index("id")
        ids = v.loading_order()                                  # zlecenia wariantu pokazujemy w kolejności załadunków
        clients = list(dict.fromkeys(str(by_id.at[i, "client"]) for i in ids if i in by_id.index and by_id.at[i, "client"]))
        est = [i for i in ids if i in by_id.index and by_id.at[i, "price_kind"] == "szacunek"]
        est_detail = [{"id": i, "price": by_id.at[i, "price_used_eur"], "rule": by_id.at[i, "price_rule"] if "price_rule" in by_id.columns else "",
                       "note": by_id.at[i, "price_note"]} for i in est]
        checks = _checks_of(ids, by_id, v.peak_ldm, v.peak_weight_t, cargo)
        sch = ev.get("schedule")
        est_revenue = sum(float(e["price"]) for e in est_detail)
        return jsonable({
            "rank": rank, "key": "+".join(sorted(v.order_ids)), "manual": manual, "order_ids": ids, "clients": clients, "estimated_ids": est,
            "estimated": est_detail, "estimated_revenue": est_revenue, "checks": checks,
            "profit_firm": ev["profit"] - est_revenue if est_detail else None,          # zysk bez przychodu z cen szacunkowych (tylko gdy wariant ma szacunki)
            "profit": ev["profit"], "profit_per_day": ev["profit"] / max(_route_days(ev), 1), "revenue": ev["revenue"], "cost": ev["total"],
            "km": ev["total_km"], "empty_km": ev["empty_km"], "days": _route_days(ev), "ldm": v.peak_ldm, "weight_t": v.peak_weight_t,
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
                               "postal": s.postal, "city": s.city, "step": lab} for s, lab in zip(r.variant.stops, step_labels(r.variant.stops))],
                    "legs": [[(float(la), float(lo)) for la, lo in leg.shape] for leg in route.legs], "leg_info": leg_info(r.variant.stops, route),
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
        base = base[::max(1, len(base) // 400)]                          # do porównania wystarczy ok. 400 punktów (odstęp kilku km): pełny kształt trasy spowalniał ten wykres ok. 25 razy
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
            out.append({"rank": rank, "ids": list(r.variant.loading_order()), "shape": [(float(x), float(y)) for x, y in pts], "at": [float(at[0]), float(at[1])],
                        "max_dev_km": float(d.max()), "profit": float(r.ev["profit"]), "revenue": float(r.ev["revenue"]), "km": float(r.ev["total_km"]),
                        "days": float(_route_days(r.ev))})                      # dymek na mapie: skład, zysk, km i czas wariantu
        return jsonable(out)

    def variant_orders(self, aid: str, order_ids: list[str]) -> list[dict]:
        """Wiersze zleceń wariantu (do tabeli szczegółów)."""
        orders = self._analysis(aid)["orders"]
        sel = orders[orders["id"].isin(set(order_ids))]
        sel = sel.set_index("id").loc[[i for i in order_ids if i in set(sel["id"])]].reset_index()
        return frame_to_rows(sel.drop(columns=["start_geo", "end_geo"], errors="ignore"))

    # ------------------------------------------------------------------ wybrany wariant: trasa (z punktami pośrednimi), koszty, krok po kroku
    @staticmethod
    def _ranked(a: dict, kind: str, key: str) -> Ranked:
        for r in a["searches"].get(kind, []):
            if "+".join(sorted(r.variant.order_ids)) == key:
                return r
        raise AnalysisGone(f"{kind}:{key}")

    @staticmethod
    def vias_in(rows: list[dict] | None) -> list[Via]:
        return [Via(id=int(v["id"]), leg=int(v["leg"]), lat=float(v["lat"]), lon=float(v["lon"])) for v in (rows or [])]

    @staticmethod
    def vias_out(vias: list[Via]) -> list[dict]:
        return [{"id": v.id, "leg": v.leg, "lat": v.lat, "lon": v.lon} for v in vias]

    def variant_detail(self, aid: str, kind: str, key: str, vias: list[dict] | None = None, event: dict | None = None, recalc: bool = False) -> dict:
        """Szczegóły wariantu jak w Streamlicie pod rankingiem: trasa po drogach z punktami pośrednimi (``vias``; ``event`` = zdarzenie z mapy
        ``add_via`` / ``move_via`` / ``remove_via`` / ``reset``, ``recalc`` = trasa od nowa z pominięciem pamięci podręcznej), koszty, harmonogram,
        przeprawy, tabela „krok po kroku” i tabela zleceń wariantu."""
        a = self._analysis(aid, searched=True)
        ctx = a["ctx"]
        p, time_ctx, orders = ctx["p"], ctx["time_ctx"], ctx["orders"]
        r = self._ranked(a, kind, key)
        v, route = r.variant, r.route
        via_list = self.vias_in(vias)
        if event:                                              # edycja na mapie: nowe punkty pośrednie względem bieżącej linii
            via_list = apply_edit(via_list, event, self._route_for(ctx, v, via_list, False))
        if recalc:
            route = self._route_for(ctx, v, via_list, True)
        elif via_list:
            route = self._route_for(ctx, v, via_list, False)
        ev = r.ev if (not via_list and not recalc) else evaluate_route(v, route, p.cost, time_ctx)
        sch = ev["schedule"]
        est_ids = set(orders.loc[orders["price_kind"] == "szacunek", "id"])
        price = dict(zip(orders["id"], orders["price_eur"]))
        steps = stop_table(v, route, orders, sch)
        otab = order_table(v, orders, est_ids)
        flags: dict[str, list[str]] = {}                          # znaczniki jakości danych tylko dla zleceń tego wariantu (nie całej analizy)
        mine = orders[orders["id"].isin(set(v.order_ids))]
        for col in ("heavy", "swapped", "date_issue", "oversize", "over_std", "extra_points", "needs", "bad_km", "tiny"):
            if col in mine.columns:
                for i in mine.loc[mine[col].fillna(False).astype(bool), "id"]:
                    flags.setdefault(i, []).append(col)
        est_in = [i for i in v.loading_order() if i in est_ids]
        late = [f"{x.order_id} {'załadunek' if x.kind == 'L' else 'rozładunek'} (+{x.late_h:.1f} h)" for x in sch.stops if x.late_h > 1e-9]
        return jsonable({
            "key": key, "kind": kind, "vias": self.vias_out(via_list),
            "map": {"stops": [{"kind": s.kind, "order_id": s.order_id, "lat": s.lat, "lon": s.lon, "country": s.country, "postal": s.postal, "city": s.city, "step": lab}
                              for s, lab in zip(v.stops, step_labels(v.stops))],
                    "legs": [[(float(la), float(lo)) for la, lo in leg.shape] for leg in route.legs], "leg_info": leg_info(v.stops, route),
                    "straight_legs": list(route.straight_legs), "error": route.error, "notes": list(route.notes)},
            "route": {"has_real": bool(route.has_real), "provider": route.provider, "km": route.km, "hours": route.hours,
                      "straight_legs": list(route.straight_legs), "error": route.error, "notes": list(route.notes), "factor": ROAD_FACTOR},
            "kpis": {"profit": ev["profit"], "revenue": ev["revenue"], "total": ev["total"], "loaded_km": ev["loaded_km"], "empty_km": ev["empty_km"],
                     "total_km": ev["total_km"], "days": ev["days"], "drive_h": ev["drive_h"], "fuel": ev["fuel"], "tolls": ev["tolls"],
                     "labor": ev["labor"], "fees": ev.get("fees", 0.0), "idle_cost": ev.get("idle_cost", 0.0), "idle_days": ev.get("idle_days", 0.0),
                     "peak_ldm": v.peak_ldm, "peak_weight_t": v.peak_weight_t, "day_cost": p.cost.day_cost_eur, "handling_h": p.cost.handling_h_per_stop,
                     "route_days": _route_days(ev), "profit_per_day": ev["profit"] / max(_route_days(ev), 1), "eur_per_km": ev["revenue"] / ev["total_km"] if ev["total_km"] else 0.0},
            "schedule": {"feasible": bool(sch.feasible), "max_late_h": sch.max_late_h, "total_h": sch.total_h, "start": from_h(sch.start_h).strftime("%d.%m %H:%M"),
                         "end": from_h(sch.end_h).strftime("%d.%m %H:%M"), "wait_h": sch.wait_h, "rest_h": sch.rest_h,
                         "auto_start": not time_ctx.params.start_at, "windows": bool(time_ctx.params.enabled)},
            "late": late,
            "crossings": [{"kind": c.kind, "name": c.name, "leg": c.leg, "icon": c.icon, "label": c.label} for c in ev["crossings"]],
            "fees": {"channel": p.cost.channel_crossing_eur, "alpine": p.cost.alpine_tunnel_eur},
            "estimated_in": est_in, "estimated_revenue": sum(float(price.get(i) or 0.0) for i in est_in),
            "steps": frame_to_rows(steps), "steps_meta": [{"kind": s.kind, "order_id": s.order_id} for s in v.stops], "orders_table": frame_to_rows(otab), "flags": flags,
            "mandatory": list(ctx["forced"]),
            "checks": _checks_of(v.loading_order(), orders.set_index("id"), v.peak_ldm, v.peak_weight_t, p.cargo),
        })

    @staticmethod
    def _route_for(ctx: dict, v, vias: list[Via], fresh: bool):
        """Trasa wariantu z punktami pośrednimi; ``fresh`` pomija pamięć podręczną (po chwilowej awarii serwera tras)."""
        if fresh:
            rc = ctx["p"].rcfg
            return route_for_variant(v, vias, rc.truck, rc.provider, rc.ors_key, rc.valhalla_url, rc.speed_kmh, rc.opts)
        return ctx["route"](v, vias)

    # ------------------------------------------------------------------ ręczna zmiana składu wariantu (usunięte / dodane zlecenia)
    def edit_variant(self, aid: str, kind: str, key: str, ids: list[str]) -> dict:
        """Układa trasę dla nowego zestawu zleceń (limit naczepy i okna czasowe obowiązują), przelicza koszty i podmienia wariant **w miejscu**
        w rankingu (bez przestawiania). Zwraca ranking, nowy klucz wariantu albo powód odmowy (``error``)."""
        a = self._analysis(aid, searched=True)
        ctx = a["ctx"]
        p, time_ctx = ctx["p"], ctx["time_ctx"]
        old = self._ranked(a, kind, key)
        mandatory = set(ctx["forced"])
        if mandatory - set(ids) and mandatory & set(old.variant.order_ids):
            return {"error": "Własnych i posiadanych zleceń nie można usunąć z wariantu - są obowiązkowe (usuń je w „Start i punkty dodatkowe”)."}
        nv, why = build_variant(ctx["orders"], ids, p.cost, p.opt, ctx["start"], ctx["waypoints"], ctx["forced"], time_ctx, ctx.get("end"))
        if nv is None:
            return {"error": why}
        route = ctx["route"](nv, [])
        new_r = Ranked(nv, route, evaluate_route(nv, route, p.cost, time_ctx))
        old_key, new_key = key, "+".join(sorted(nv.order_ids))
        lst, n_main = [], 0
        for i, r in enumerate(a["searches"][kind]):
            rk = "+".join(sorted(r.variant.order_ids))
            if rk == old_key:
                lst.append(new_r)
            elif rk != new_key:
                lst.append(r)
            else:
                continue
            if i < a["n_main"][kind]:
                n_main += 1
        a["searches"][kind] = lst
        a["n_main"][kind] = n_main
        mk = a.setdefault("manual_keys", {}).setdefault(kind, set())
        mk.discard(old_key)
        mk.add(new_key)
        return {"ranking": self.ranking_out(a, kind), "key": new_key, "ids": list(nv.order_ids)}

    def reorder_variant(self, aid: str, kind: str, key: str, stops: list[dict]) -> dict:
        """Ręczna kolejność przystanków wariantu (przeciąganie w „Przebiegu krok po kroku”): ten sam skład zleceń i klucz, nowa trasa, koszty i harmonogram. Wariant zmienia się
        **w miejscu** w rankingu (bez przestawiania). Odpowiedź niesie ranking i kolejność albo powód odmowy (``error``)."""
        a = self._analysis(aid, searched=True)
        ctx = a["ctx"]
        p, time_ctx = ctx["p"], ctx["time_ctx"]
        old = self._ranked(a, kind, key)
        nv, why = reorder_stops(old.variant, stops, ctx["orders"], p.opt.max_ldm, p.opt.max_weight_t)
        if nv is None:
            return {"error": why}
        route = ctx["route"](nv, [])
        new_r = Ranked(nv, route, evaluate_route(nv, route, p.cost, time_ctx))
        a["searches"][kind] = [new_r if "+".join(sorted(r.variant.order_ids)) == key else r for r in a["searches"][kind]]
        a.setdefault("manual_keys", {}).setdefault(kind, set()).add(key)
        return {"ranking": self.ranking_out(a, kind), "key": key, "ids": list(nv.order_ids), "stops": [{"kind": s.kind, "order_id": s.order_id} for s in nv.stops]}

    # ------------------------------------------------------------------ diagnostyka kodu pocztowego
    def check_postal(self, country: str, postal: str, city: str = "", online: bool = True) -> dict:
        """Jak położenie kodu jest odczytywane: warianty zapisu, kroki wyszukiwania i źródło współrzędnych (lokalna baza / online / cache / przybliżenie)."""
        g = Geocoder(online=online)
        c, pc = str(country).strip().upper(), str(postal).strip()
        steps: list[str] = []
        lat, lon, src = g.locate(c, pc, str(city or "").strip(), trace=steps)
        return jsonable({"country": c, "postal": pc, "lat": lat, "lon": lon, "src": src, "candidates": postal_candidates(c, pc), "steps": steps,
                         "db": g.db.stats(), "cache_report": g.cache_report})

    def postal_status(self, online: bool = True) -> dict:
        g = Geocoder(online=online)
        return jsonable({"db": g.db.stats(), "cache_report": g.cache_report})

    # ------------------------------------------------------------------ zapisane rankingi
    def ranking_frame(self, aid: str, kind: str, keys: list[str], firm: bool = False) -> pd.DataFrame:
        """Tabela wariantów (jak w Streamlicie) dla wskazanych kluczy, w podanej kolejności."""
        a = self._analysis(aid, searched=True)
        by_key = {"+".join(sorted(r.variant.order_ids)): r for r in a["searches"].get(kind, [])}
        picked = [by_key[k] for k in keys if k in by_key]
        orders = a["ctx"]["orders"]
        clients = dict(zip(orders["id"], orders["client"]))
        est_ids = set(orders.loc[orders["price_kind"] == "szacunek", "id"])
        frame = ranked_to_frame(picked, clients, est_ids)
        if firm and len(frame):
            price = dict(zip(orders["id"], orders["price_eur"]))
            vals = [round(r.ev["profit"] - sum(float(price.get(i) or 0.0) for i in r.variant.order_ids if i in est_ids)) for r in picked]
            frame.insert(frame.columns.get_loc("Zysk (EUR)") + 1, "Zysk bez szac. (EUR)", vals)
        return frame

    def save_ranking(self, aid: str, kind: str, keys: list[str], name: str, overwrite: bool, firm: bool = False) -> str:
        return self.store.save_ranking(name, self.ranking_frame(aid, kind, keys, firm), overwrite=overwrite)

    def list_rankings(self) -> list[dict]:
        return frame_to_rows(self.store.list_tables("ranking"))

    def load_ranking(self, name: str) -> dict:
        df = self.store.load_ranking(name)
        return {"columns": [str(c) for c in df.columns], "rows": frame_to_rows(df)}

    def delete_ranking(self, name: str) -> bool:
        return self.store.delete("ranking", name)
