"""Kalkulator: ręcznie układane i edytowane plany tras (warianty) dla konkretnych pojazdów.

Plan to zapis stanu pracy: zlecenia (z możliwością poprawiania danych), kolejność punktów trasy
(załadunki L, rozładunki U i dodatkowe punkty W) oraz punkty pośrednie na mapie (vias).
Wszystko jest zwykłymi słownikami/listami, żeby dało się je zapisać w bazie jako JSON.
"""
from __future__ import annotations

import copy
import math
from datetime import date, datetime

import pandas as pd

from .cargo import MAX_LDM, MAX_T
from .costs import CostParams, profit
from .geo import ROAD_FACTOR, haversine_km
from .optimizer import Stop, Variant

ORDER_FIELDS = (
    "id", "uid", "client", "source", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city",
    "start_lat", "start_lon", "end_lat", "end_lon", "load_date", "unload_date",
    "load_from", "load_to", "unload_from", "unload_to", "weight_t", "ldm", "price_eur", "distance_km",
    "load_type", "description", "note", "dispatcher", "pay_status", "pay_term_days", "extra_pay_eur", "cancelled",
    "price_estimated", "price_note", "price_rule",            # cena szacunkowa (nie z oferty): znacznik, opis wyliczenia i nazwa reguły - do wyróżnienia w tabeli
    "pool_fmt")                                                # format ustawień, z którego listy zleceń (pula Symulatora) pochodzi zlecenie; puste = wpisane ręcznie
PAY_STATUSES = ("nieopłacone", "opłacone", "przeterminowane")
PAY_TERMS = (7, 15, 21, 30, 40, 45, 60)
TEXT_FIELDS = ("dispatcher", "pay_status", "id", "uid", "client", "source", "start_country", "start_postal", "start_city", "end_country", "end_postal",
               "end_city", "load_type", "description", "note", "price_note", "price_rule", "pool_fmt")
BOOL_FIELDS = ("cancelled", "price_estimated")
DATE_FIELDS = ("load_date", "unload_date")
STAMP_FIELDS = ("load_from", "load_to", "unload_from", "unload_to")
NUM_FIELDS = ("pay_term_days", "extra_pay_eur", "weight_t", "ldm", "price_eur", "distance_km", "start_lat", "start_lon", "end_lat", "end_lon")
LOCATION_FIELDS = ("start_country", "start_postal", "end_country", "end_postal")


def new_plan(name: str = "") -> dict:
    return {"name": name, "note": "", "orders": [], "stops": [], "vias": [], "paid_sections": []}


def _blank(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x)) or x is pd.NaT or (isinstance(x, str) and not x.strip())


def _iso(x, with_time: bool = False):
    if _blank(x):
        return None
    ts = pd.Timestamp(x)
    return ts.isoformat(timespec="minutes") if with_time else ts.date().isoformat()


def _num(x):
    if _blank(x):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def clean_order(row: dict) -> dict:
    """Ujednolica zlecenie do postaci zapisywanej w planie (daty jako tekst ISO, liczby jako float, brak = None)."""
    out = {}
    for f in ORDER_FIELDS:
        v = row.get(f)
        if f in TEXT_FIELDS:
            out[f] = "" if _blank(v) else str(v).strip()
        elif f in BOOL_FIELDS:
            out[f] = bool(v) if not _blank(v) else False
        elif f in DATE_FIELDS:
            out[f] = _iso(v)
        elif f in STAMP_FIELDS:
            out[f] = _iso(v, with_time=True)
        else:
            out[f] = _num(v)
    for f in ("start_country", "end_country"):
        out[f] = out[f].upper()
    out["ldm"] = out["ldm"] or 0.0
    out["weight_t"] = out["weight_t"] or 0.0
    out["price_eur"] = out["price_eur"] or 0.0
    out["extra_pay_eur"] = out["extra_pay_eur"] or 0.0
    if out["pay_status"] not in PAY_STATUSES:
        out["pay_status"] = PAY_STATUSES[0]
    if out["pay_term_days"] is not None:
        out["pay_term_days"] = int(out["pay_term_days"])
    return out


def normalize_plan(plan: dict) -> dict:
    """Uzupełnia plan zapisany w starszej wersji (brakujące pola zleceń i planu) - bez zmiany jego treści."""
    for k, default in (("name", ""), ("note", ""), ("orders", []), ("stops", []), ("vias", []), ("start_at", None),
                       ("paid_sections", []), ("start", None), ("start_base", False)):
        plan.setdefault(k, default)
    if plan["start_at"]:                                     # nieczytelna data wyjazdu (zapisana dawniej przez API) nie może blokować całej listy tras
        try:
            datetime.fromisoformat(plan["start_at"])
        except (TypeError, ValueError):
            plan["start_at"] = None
    plan["orders"] = [clean_order(o) for o in plan["orders"]]
    return plan


def order_revenue(o: dict) -> float:
    """Przychód zlecenia: fracht, a dla zlecenia anulowanego - tylko dodatkowe wynagrodzenie (odszkodowanie za anulowanie)."""
    return float(o.get("extra_pay_eur") or 0.0) if o.get("cancelled") else float(o.get("price_eur") or 0.0)


def order_ids(plan: dict) -> list[str]:
    return [o["id"] for o in plan["orders"]]


def _pair(oid: str) -> list[dict]:
    return [{"kind": "L", "order_id": oid}, {"kind": "U", "order_id": oid}]


def add_orders(plan: dict, rows: list[dict], sequence: list | None = None) -> list[str]:
    """Dodaje zlecenia (L i U na końcu trasy). Zwraca numery faktycznie dodanych (duplikaty numerów pomija).
    ``sequence`` = kolejność ich przystanków [(rodzaj, numer)…], np. z wariantu Symulatora (L A, L B, U B, U A): bez niej każde
    zlecenie jedzie osobno (załadunek, rozładunek), co przy łączeniu ładunków wydłuża trasę. Niekompletna lub błędna kolejność jest pomijana."""
    have = set(order_ids(plan))
    added = []
    for row in rows:
        o = clean_order(row)
        if not o["id"] or o["id"] in have:
            continue
        plan["orders"].append(o)
        plan["stops"] += _pair(o["id"])
        have.add(o["id"])
        added.append(o["id"])
    if sequence and added:
        _apply_sequence(plan, set(added), sequence)
    return added


def insert_order(plan: dict, row: dict, load_at: int, unload_at: int) -> str | None:
    """Dodaje zlecenie w środek trasy: załadunek przed punktem o indeksie ``load_at``, rozładunek przed punktem ``unload_at`` (oba indeksy
    z dotychczasowej listy punktów, ``unload_at`` >= ``load_at``; ``len(stops)`` = na końcu). Zwraca numer zlecenia albo None (numer zajęty)."""
    o = clean_order(row)
    n = len(plan["stops"])
    if not o["id"] or o["id"] in order_ids(plan) or not (0 <= load_at <= unload_at <= n):
        return None
    plan["orders"].append(o)
    plan["stops"].insert(load_at, {"kind": "L", "order_id": o["id"]})
    plan["stops"].insert(unload_at + 1, {"kind": "U", "order_id": o["id"]})
    plan["vias"] = []
    return o["id"]


def _apply_sequence(plan: dict, ids: set[str], sequence: list) -> bool:
    """Układa dopiero co dodane przystanki zleceń ``ids`` (leżą na końcu planu) w podanej kolejności; każde zlecenie musi mieć
    dokładnie jeden załadunek przed rozładunkiem. Zwraca, czy kolejność zastosowano."""
    seq = [(str(k).upper(), str(i)) for k, i in sequence if str(k).upper() in ("L", "U") and str(i) in ids]
    pos: dict[str, dict[str, int]] = {i: {} for i in ids}
    for n, (k, i) in enumerate(seq):
        if k in pos[i]:
            return False                                       # powtórzony załadunek lub rozładunek
        pos[i][k] = n
    if any(set(p) != {"L", "U"} or p["L"] > p["U"] for p in pos.values()):
        return False
    tail = [s for s in plan["stops"] if s.get("order_id") in ids and s.get("kind") in ("L", "U")]
    if len(tail) != 2 * len(ids) or plan["stops"][-len(tail):] != tail:       # przystanki zleceń muszą leżeć na końcu planu
        return False
    plan["stops"] = plan["stops"][:-len(tail)] + [{"kind": k, "order_id": i} for k, i in seq]
    plan["vias"] = []
    return True


def remove_order(plan: dict, oid: str) -> None:
    plan["orders"] = [o for o in plan["orders"] if o["id"] != oid]
    plan["stops"] = [s for s in plan["stops"] if s.get("order_id") != oid]
    plan["vias"] = []                      # odcinki się przesunęły - punkty pośrednie przestają pasować


def next_waypoint_id(plan: dict) -> str:
    used = {s["order_id"] for s in plan["stops"] if s["kind"] == "W"}
    n = 1
    while f"P{n}" in used:
        n += 1
    return f"P{n}"


def add_waypoint(plan: dict, country: str, postal: str, city: str, lat: float, lon: float, note: str = "",
                 position: int | None = None) -> str:
    wid = next_waypoint_id(plan)
    stop = {"kind": "W", "order_id": wid, "country": country.strip().upper(), "postal": postal.strip(),
            "city": city.strip(), "lat": float(lat), "lon": float(lon), "note": note.strip()}
    if position is None or position >= len(plan["stops"]):
        plan["stops"].append(stop)
    else:
        plan["stops"].insert(max(position, 0), stop)
    plan["vias"] = []
    return wid


def remove_stop(plan: dict, index: int) -> None:
    """Punkt dodatkowy usuwa się osobno; usunięcie załadunku lub rozładunku usuwa całe zlecenie."""
    if not 0 <= index < len(plan["stops"]):
        return
    s = plan["stops"][index]
    if s["kind"] == "W":
        del plan["stops"][index]
        plan["vias"] = []
    else:
        remove_order(plan, s["order_id"])


def reorder(plan: dict, new_order: list[int]) -> None:
    """Ustawia kolejność punktów wg listy indeksów dotychczasowej kolejności (musi być permutacją)."""
    if sorted(new_order) != list(range(len(plan["stops"]))):
        raise ValueError("Kolejność musi zawierać każdy punkt dokładnie raz.")
    plan["stops"] = [plan["stops"][i] for i in new_order]
    plan["vias"] = []


def move_stop(plan: dict, index: int, delta: int) -> None:
    j = index + delta
    if not (0 <= index < len(plan["stops"]) and 0 <= j < len(plan["stops"])):
        return
    plan["stops"][index], plan["stops"][j] = plan["stops"][j], plan["stops"][index]
    plan["vias"] = []


EDITABLE_ORDER_FIELDS = tuple(f for f in ORDER_FIELDS if f not in
                              ("start_lat", "start_lon", "end_lat", "end_lon", "load_from", "load_to", "unload_from",
                               "unload_to", "source", "description", "load_type", "distance_km", "price_estimated", "price_note", "price_rule", "pool_fmt", "uid"))


def orders_differ(plan: dict, rows: list[dict]) -> bool:
    """Czy tabela zleceń z edytora różni się od planu (zmiana wartości, nowy lub usunięty wiersz)?
    Nowy wiersz liczy się dopiero, gdy ma kraj i kod załadunku oraz rozładunku - do tego czasu można go spokojnie
    uzupełniać (plan nie jest zapisywany ani przeliczany)."""
    old = {o["id"]: o for o in plan["orders"]}
    new = {}
    for r in rows:
        o = clean_order(r)
        if not o["id"] or o["id"] in new:
            continue
        if o["id"] not in old and not all(o[f] for f in LOCATION_FIELDS):
            continue
        new[o["id"]] = o
    if list(new) != list(old):
        return True
    return any(new[i][f] != old[i].get(f) for i in new for f in EDITABLE_ORDER_FIELDS)


def stop_edits_pending(plan: dict, numbers: list, deletes: list, notes: list | None = None) -> bool:
    """Czy tabela kolejności zawiera jakąkolwiek zmianę (numer inny niż pozycja, usunięcie, nowa uwaga)?"""
    for i, s in enumerate(plan["stops"]):
        if i < len(deletes) and deletes[i]:
            return True
        n = numbers[i] if i < len(numbers) else None
        if n is not None and n == n and float(n) != i + 1:
            return True
        if s["kind"] == "W" and notes is not None and i < len(notes) and notes[i] is not None and notes[i] == notes[i] \
                and str(notes[i]) != s.get("note", ""):
            return True
    return False


def apply_stop_edits(plan: dict, numbers: list, deletes: list, notes: list | None = None) -> set:
    """Wynik edycji tabeli kolejności: ``numbers`` = nowe numery kolejności (mniejszy = wcześniej, remis = dotychczasowa
    kolejność), ``deletes`` = punkty do usunięcia (punkt dodatkowy znika sam; załadunek/rozładunek usuwa całe zlecenie),
    ``notes`` = uwagi punktów dodatkowych. Zwraca numery usuniętych zleceń."""
    stops = plan["stops"]
    n = len(stops)
    if not (len(numbers) == len(deletes) == n):
        raise ValueError("Tabela kolejności ma inną liczbę wierszy niż plan.")
    drop_orders = {s["order_id"] for s, d in zip(stops, deletes) if d and s["kind"] != "W"}
    keep = [i for i, (s, d) in enumerate(zip(stops, deletes)) if not (d and s["kind"] == "W") and s["order_id"] not in drop_orders]
    keep.sort(key=lambda i: (float(numbers[i]) if numbers[i] is not None and numbers[i] == numbers[i] else i + 1, i))
    new_stops = []
    for i in keep:
        st_ = dict(stops[i])
        if st_["kind"] == "W" and notes is not None and notes[i] is not None and notes[i] == notes[i]:
            st_["note"] = str(notes[i])
        new_stops.append(st_)
    changed = [(x["kind"], x["order_id"]) for x in new_stops] != [(x["kind"], x["order_id"]) for x in stops]
    plan["stops"] = new_stops
    plan["orders"] = [o for o in plan["orders"] if o["id"] not in drop_orders]
    if changed:
        plan["vias"] = []
    return drop_orders


def update_orders(plan: dict, rows: list[dict], geocode=None) -> dict:
    """Wczytuje poprawioną tabelę zleceń (kolejność wierszy dowolna). Brakujące numery = usunięte zlecenia,
    nowe numery = nowe zlecenia. Gdy zmienił się kraj/kod, współrzędne są ustalane ponownie przez ``geocode(country,
    postal) -> (lat, lon)``. Zwraca {"added": [...], "removed": [...], "relocated": [...]}."""
    old = {o["id"]: o for o in plan["orders"]}
    new = []
    added, relocated, seen = [], [], set()
    for row in rows:
        o = clean_order(row)
        if not o["id"] or o["id"] in seen:               # puste i powtórzone numery pomijamy
            continue
        seen.add(o["id"])
        prev = old.get(o["id"])
        if prev is not None and prev.get("price_estimated") and o["price_eur"] != prev.get("price_eur"):
            o["price_estimated"], o["price_note"], o["price_rule"] = False, "", ""     # cenę wpisano ręcznie: to już nie szacunek
        if prev is not None:                             # zmiana daty unieważnia stare okno godzinowe z oferty
            for date_f, (from_f, to_f) in (("load_date", ("load_from", "load_to")),
                                           ("unload_date", ("unload_from", "unload_to"))):
                if prev[date_f] != o[date_f]:
                    o[from_f] = o[to_f] = None
        for side in ("start", "end"):
            changed = prev is None or any(prev[f"{side}_{k}"] != o[f"{side}_{k}"] for k in ("country", "postal"))
            have_code = bool(o[f"{side}_country"] and o[f"{side}_postal"])
            if changed and not have_code:                # kod wykasowany: stare współrzędne już nie pasują
                o[f"{side}_lat"] = o[f"{side}_lon"] = None
            elif (changed or o[f"{side}_lat"] is None) and geocode is not None and have_code:
                o[f"{side}_lat"], o[f"{side}_lon"] = geocode(o[f"{side}_country"], o[f"{side}_postal"])
                if prev is not None:
                    relocated.append(o["id"])
        if prev is None:
            added.append(o["id"])
        new.append(o)
    new_ids = {o["id"] for o in new}
    removed = [i for i in old if i not in new_ids]
    plan["orders"] = new
    stops = [s for s in plan["stops"] if s["kind"] == "W" or s["order_id"] in new_ids]
    for oid in added:
        stops += _pair(oid)
    plan["stops"] = stops
    if added or removed or relocated:
        plan["vias"] = []
    return {"added": added, "removed": removed, "relocated": sorted(set(relocated))}


def _order_map(plan: dict) -> dict:
    return {o["id"]: o for o in plan["orders"]}


def data_warnings(plan: dict) -> list[str]:
    """Podejrzane dane zleceń: pokazujemy je razem z problemami planu, ale niczego nie blokują (w odróżnieniu od ``validate``)."""
    day = lambda iso: ".".join(reversed(str(iso)[:10].split("-")))
    return [f"Zlecenie {o['id']}: data rozładunku ({day(o['unload_date'])}) jest przed datą załadunku ({day(o['load_date'])})." for o in plan["orders"]
            if not o.get("cancelled") and o.get("load_date") and o.get("unload_date") and str(o["unload_date"]) < str(o["load_date"])]


def validate(plan: dict, max_ldm: float = MAX_LDM, max_t: float = MAX_T) -> list[str]:
    """Problemy planu: załadunek po rozładunku, brak punktu zlecenia, przeładowanie naczepy."""
    problems = []
    omap = _order_map(plan)
    seen_l, seen_u = set(), set()
    load_ldm = load_t = peak_ldm = peak_t = 0.0
    peak_ldm_at = peak_t_at = ""
    for s in plan["stops"]:
        if s["kind"] == "W":
            continue
        o = omap.get(s["order_id"])
        if o is None:
            problems.append(f"Punkt trasy wskazuje nieistniejące zlecenie {s['order_id']}.")
            continue
        if s["kind"] == "L":
            seen_l.add(s["order_id"])
            load_ldm += o["ldm"]
            load_t += o["weight_t"]
            if load_ldm > peak_ldm:
                peak_ldm, peak_ldm_at = load_ldm, s["order_id"]
            if load_t > peak_t:
                peak_t, peak_t_at = load_t, s["order_id"]
        else:
            if s["order_id"] not in seen_l:
                problems.append(f"Zlecenie {s['order_id']}: rozładunek jest przed załadunkiem.")
            seen_u.add(s["order_id"])
            load_ldm -= o["ldm"]
            load_t -= o["weight_t"]
    for oid in omap:
        if oid not in seen_l or oid not in seen_u:
            problems.append(f"Zlecenie {oid} nie ma w trasie załadunku lub rozładunku.")
    if peak_ldm > max_ldm + 1e-9:
        problems.append(f"Przeładowanie naczepy: po załadunku {peak_ldm_at} jest na niej {peak_ldm:.1f} LDM (limit {max_ldm:g}). Rozładuj wcześniej inne zlecenie albo zmień kolejność punktów.")
    if peak_t > max_t + 1e-9:
        problems.append(f"Przeładowanie naczepy: po załadunku {peak_t_at} jest na niej {peak_t:.1f} t (limit {max_t:g}). Rozładuj wcześniej inne zlecenie albo zmień kolejność punktów.")
    for o in plan["orders"]:
        if not o.get("cancelled") and not (o.get("ldm") or 0) and not (o.get("weight_t") or 0):
            problems.append(f"Zlecenie {o['id']}: brak LDM i wagi - nie da się sprawdzić, czy ładunek zmieści się w aucie (uzupełnij w tabeli).")
    for o in plan["orders"]:
        if o["start_lat"] is None or o["end_lat"] is None:
            problems.append(f"Zlecenie {o['id']}: nie ustalono położenia kodu pocztowego (sprawdź kraj i kod).")
    return problems


def peaks(plan: dict) -> tuple[float, float]:
    omap = _order_map(plan)
    cur_l = cur_t = pk_l = pk_t = 0.0
    for s in plan["stops"]:
        o = omap.get(s.get("order_id")) if s["kind"] != "W" else None
        if o is None:
            continue
        sign = 1 if s["kind"] == "L" else -1
        cur_l, cur_t = max(cur_l + sign * o["ldm"], 0.0), max(cur_t + sign * o["weight_t"], 0.0)
        pk_l, pk_t = max(pk_l, cur_l), max(pk_t, cur_t)
    return pk_l, pk_t


def orders_frame(plan: dict) -> pd.DataFrame:
    """Zlecenia planu jako tabela zgodna z resztą aplikacji (daty jako date/Timestamp, ceny w price_eur)."""
    rows = []
    for o in plan["orders"]:
        r = dict(o)
        for f in DATE_FIELDS:
            r[f] = date.fromisoformat(o[f]) if o[f] else None
        for f in STAMP_FIELDS:
            r[f] = datetime.fromisoformat(o[f]) if o[f] else None
        for f in NUM_FIELDS:
            r[f] = float("nan") if o[f] is None else o[f]
        pts = [o["start_lat"], o["start_lon"], o["end_lat"], o["end_lon"]]
        r["distance_est_km"] = round(float(haversine_km(*pts)) * ROAD_FACTOR) if None not in pts else float("nan")
        r["price_used_eur"] = o["price_eur"]
        for extra in ("vehicles", "body", "extras", "status", "defaults_used"):
            r.setdefault(extra, "")
        rows.append(r)
    cols = list(ORDER_FIELDS) + ["distance_est_km", "price_used_eur", "vehicles", "body", "extras", "status", "defaults_used"]
    return pd.DataFrame(rows, columns=cols)


def vehicle_start(vehicle: dict, geocode) -> Stop | None:
    """Miejsce startu pojazdu z rejestru (kraj + kod); None, gdy nie podano."""
    if not vehicle.get("start_country") or not vehicle.get("start_postal"):
        return None
    lat, lon = geocode(vehicle["start_country"], vehicle["start_postal"])
    return Stop(order_id="START", kind="S", country=vehicle["start_country"], postal=vehicle["start_postal"],
                city=vehicle.get("start_city", "") or "", lat=float(lat), lon=float(lon))


def plan_start(plan: dict, vehicle: dict, geocode, chain: dict | None = None) -> Stop | None:
    """Punkt startowy trasy: własny punkt wariantu (``plan["start"]``); bez niego - koniec poprzedniej trasy auta (``chain`` = kraj, kod, miejscowość
    i współrzędne ostatniego rozładunku), bo tam auto faktycznie stoi; bez poprzedniej trasy albo gdy wariant wymusza bazę (``start_base``) -
    miejsce startu pojazdu z rejestru."""
    s = plan.get("start")
    if s and s.get("country") and s.get("postal") and s.get("lat") is not None and s.get("lon") is not None:
        return Stop(order_id="START", kind="S", country=s["country"], postal=s["postal"], city=s.get("city", "") or "",
                    lat=float(s["lat"]), lon=float(s["lon"]))
    if chain and not plan.get("start_base") and chain.get("lat") is not None and chain.get("lon") is not None:
        return Stop(order_id="START", kind="S", country=chain["country"], postal=chain["postal"], city=chain.get("city", "") or "",
                    lat=float(chain["lat"]), lon=float(chain["lon"]))
    return vehicle_start(vehicle, geocode)


def to_variant(plan: dict, start: Stop | None, cost: CostParams) -> Variant | None:
    """Zamienia plan na Variant (ten sam typ co wyniki optymalizatora), z kosztami szacunkowymi (linia prosta × 1,3)."""
    omap = _order_map(plan)
    stops: list[Stop] = [start] if start else []
    for s in plan["stops"]:
        if s["kind"] == "W":
            stops.append(Stop(s["order_id"], "W", s["country"], s["postal"], s["city"], s["lat"], s["lon"]))
            continue
        o = omap.get(s["order_id"])
        if o is None:
            continue
        side = "start" if s["kind"] == "L" else "end"
        lat, lon = o[f"{side}_lat"], o[f"{side}_lon"]
        if lat is None or lon is None:
            return None
        stops.append(Stop(o["id"], s["kind"], o[f"{side}_country"], o[f"{side}_postal"], o[f"{side}_city"], lat, lon))
    if len(stops) < 2:
        return None
    pts = [(s.lat, s.lon) for s in stops]
    legs = [float(haversine_km(a[0], a[1], b[0], b[1])) * ROAD_FACTOR for a, b in zip(pts, pts[1:])]
    km = sum(legs)
    on_board, loaded = set(), 0.0
    if stops[0].kind == "L":
        on_board.add(stops[0].order_id)
    for leg, nxt in zip(legs, stops[1:]):
        loaded += leg if on_board else 0.0
        on_board.add(nxt.order_id) if nxt.kind == "L" else on_board.discard(nxt.order_id)
    revenue = sum(order_revenue(o) for o in plan["orders"])
    n_cargo = sum(1 for s in stops if s.kind in ("L", "U"))
    n_wp = sum(1 for s in stops if s.kind == "W")
    c = profit(revenue, km, n_cargo, cost, extra_h=n_wp * cost.waypoint_stop_h)
    pk_l, pk_t = peaks(plan)
    return Variant(order_ids=[o["id"] for o in plan["orders"]], stops=stops, revenue=revenue, cost=c,
                   profit=c["profit"], total_km=km, loaded_km=loaded, empty_km=km - loaded, detour_km=0.0,
                   days=c["days"], drive_h=c["drive_h"], peak_ldm=pk_l, peak_weight_t=pk_t)


def start_of_variant(variant: Variant) -> dict | None:
    """Punkt początkowy wariantu z Symulatora (przystanek „S”) jako własny start planu ``{country, postal, city, lat, lon}``;
    None, gdy wariant nie ma ustalonego punktu początkowego (Symulator nie dostał punktu początkowego)."""
    st = next((x for x in variant.stops if x.kind == "S"), None)
    if st is None or not str(st.country or "").strip() or not str(st.postal or "").strip():
        return None
    return {"country": str(st.country).strip().upper(), "postal": str(st.postal).strip(), "city": str(st.city or "").strip(),
            "lat": float(st.lat), "lon": float(st.lon)}


def apply_start(plan: dict, start: dict | None, base: bool = False, start_at: str | None = None) -> None:
    """Ustawia punkt startowy planu (``start`` = własny punkt albo None = automatyczny) i datę wyjazdu (``start_at`` ISO albo None = automatycznie).
    Zmiana punktu czyści punkty pośrednie pierwszego odcinka (dotyczyły starej drogi)."""
    if start != plan.get("start") or bool(plan.get("start_base")) != bool(base):
        plan["start"] = start
        plan["start_base"] = bool(base)
        plan["vias"] = [v for v in plan["vias"] if int(v["leg"]) != 0]
    plan["start_at"] = start_at or None


def from_variant(variant: Variant, orders: pd.DataFrame, plan: dict | None = None, start_at=None) -> dict:
    """Plan z wariantu wyszukiwarki: zlecenia (z danymi z tabeli), dokładnie ta sama kolejność punktów i - gdy wariant ma ustalony punkt początkowy -
    ten sam punkt startowy (własny start trasy w Kalkulatorze) z ręcznie podaną datą wyjazdu ``start_at`` (datetime albo tekst ISO; bez niej wyjazd
    jest automatyczny). Bez punktu początkowego start liczy Kalkulator (koniec poprzedniej trasy auta albo baza pojazdu)."""
    plan = plan or new_plan()
    by_id = {r["id"]: r for r in orders.to_dict("records")}
    rows = []
    for oid in variant.order_ids:
        r = by_id.get(oid)
        if r is not None:
            rows.append({**r, "price_eur": r.get("price_used_eur", r.get("price_eur"))})
    plan["orders"] = [clean_order(r) for r in rows]
    have = {o["id"] for o in plan["orders"]}
    stops = []
    for s in variant.stops:
        if s.kind == "S":
            continue
        if s.kind == "W":
            stops.append({"kind": "W", "order_id": s.order_id, "country": s.country, "postal": s.postal,
                          "city": s.city, "lat": s.lat, "lon": s.lon, "note": ""})
        elif s.order_id in have:
            stops.append({"kind": s.kind, "order_id": s.order_id})
    plan["stops"] = stops
    plan["vias"] = []
    start = start_of_variant(variant)
    if start is not None:
        at = start_at.isoformat(timespec="minutes") if hasattr(start_at, "isoformat") else (str(start_at) if start_at else None)
        apply_start(plan, start, False, at)
    return plan


def plan_signature(plan: dict) -> tuple:
    """Podpis zawartości planu (zmienia się przy każdej zmianie trasy, kosztów lub danych) - do cache tras."""
    return (tuple(tuple(sorted(copy.deepcopy(o).items(), key=lambda kv: kv[0])) for o in plan["orders"]),
            tuple(tuple(sorted(s.items())) for s in plan["stops"]),
            tuple((v["leg"], round(v["lat"], 5), round(v["lon"], 5)) for v in plan["vias"]))
