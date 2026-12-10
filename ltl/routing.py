"""Trasy rzeczywiste po drogach dostępnych dla ciężarówek.

Dostawcy:
* ``valhalla`` - publiczny serwer FOSSGIS (profil ``truck``, bez klucza; fair use) lub własny,
* ``ors``      - OpenRouteService (profil ``driving-hgv``, wymaga klucza API),
* ``fallback`` - proste odcinki (haversine * 1.3), gdy routing jest niedostępny. Wynik jest
  wtedy oznaczony ``is_real = False``.

Trasa jest liczona dla listy punktów: ``break`` (załadunki/rozładunki) i ``through``
(punkty pośrednie przeciągnięte na mapie).
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from collections import OrderedDict
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

from .geo import ROAD_FACTOR, haversine_km
from .regions import (detour_candidates, in_switzerland, shape_in_switzerland,
                      switzerland_exclusion_polygon)

VALHALLA_URL = os.environ.get("VALHALLA_URL", "https://valhalla1.openstreetmap.de")
ORS_URL = "https://api.openrouteservice.org"


@dataclass(frozen=True)
class TruckProfile:
    gross_weight_t: float = 40.0
    axle_load_t: float = 11.5
    height_m: float = 4.0
    width_m: float = 2.55
    length_m: float = 16.5
    hazmat: bool = False


@dataclass(frozen=True)
class RouteOptions:
    avoid_switzerland: bool = True     # trasa nie może przebiegać przez Szwajcarię


@dataclass
class Leg:
    """Odcinek między dwoma kolejnymi punktami zatrzymania (załadunek/rozładunek)."""
    shape: list            # [(lat, lon), ...]
    km: float
    hours: float
    maneuvers: list = field(default_factory=list)   # [{'type', 'names', 'instruction', 'begin', 'end'}]
    via_switzerland: bool = False                   # nie udało się ominąć Szwajcarii
    note: str = ""                                  # uwaga o uproszczeniu zapytania (np. przyciągnięcie punktów do dróg głównych)


@dataclass
class RouteResult:
    legs: list = field(default_factory=list)
    provider: str = ""
    is_real: bool = False          # wszystkie odcinki po drogach
    error: str = ""
    straight_legs: list = field(default_factory=list)  # numery odcinków liczonych linią prostą

    @property
    def notes(self) -> list:
        """Uwagi o odcinkach wyznaczonych po uproszczeniu zapytania (np. punkty przyciągnięte do dróg głównych)."""
        return [f"odcinek {i + 1}: {leg.note}" for i, leg in enumerate(self.legs) if getattr(leg, "note", "")]

    @property
    def switzerland_legs(self) -> list:
        return [i for i, leg in enumerate(self.legs) if leg.via_switzerland]

    @property
    def has_real(self) -> bool:
        return len(self.straight_legs) < len(self.legs)

    @property
    def km(self) -> float:
        return sum(leg.km for leg in self.legs)

    @property
    def hours(self) -> float:
        return sum(leg.hours for leg in self.legs)


class RoutingError(RuntimeError):
    """Błąd sieci / nieoczekiwana odpowiedź - dalsze zapytania nie mają sensu."""


class RoutingHTTPError(RoutingError):
    """Serwer odpowiedział błędem HTTP dla tego zapytania (np. za długi odcinek) - inne odcinki mogą się udać."""

    def __init__(self, msg: str, too_long: bool = False):
        super().__init__(msg)
        self.too_long = too_long


# ----------------------------------------------------------- polyline

def decode_polyline(encoded: str, precision: int = 6) -> list[tuple[float, float]]:
    """Dekoder 'encoded polyline' (Valhalla: precision=6, ORS/Google: 5). Zwraca (lat, lon)."""
    factor = 10 ** precision
    coords, idx, lat, lon = [], 0, 0, 0
    while idx < len(encoded):
        for is_lon in (False, True):
            shift = result = 0
            while True:
                b = ord(encoded[idx]) - 63
                idx += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_lon:
                lon += delta
            else:
                lat += delta
        coords.append((lat / factor, lon / factor))
    return coords


def encode_polyline(coords, precision: int = 6) -> str:
    factor, out, plat, plon = 10 ** precision, [], 0, 0
    for lat, lon in coords:
        for cur, prev in ((round(lat * factor), plat), (round(lon * factor), plon)):
            v = cur - prev
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        plat, plon = round(lat * factor), round(lon * factor)
    return "".join(out)


# ----------------------------------------------------------- providers

TRANSIENT_HTTP = (429, 502, 503, 504)          # chwilowe błędy serwera tras - warto spróbować ponownie


def _post(url: str, payload: dict, headers: dict | None = None, timeout: float = 25.0) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "UmoyaLogis-LTL/1.0", **(headers or {})},
    )
    for attempt in range(3):
        try:
            with _REQUESTS, urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:200]
            if e.code in TRANSIENT_HTTP and attempt < 2:           # serwer przeciążony (publiczna Valhalla): chwila przerwy i drugie podejście
                time.sleep(1.5 * (attempt + 1))
                continue
            too_long = "max distance" in detail or '"error_code":154' in detail.replace(" ", "")
            raise RoutingHTTPError(f"HTTP {e.code}: {detail}", too_long) from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, socket.gaierror):
                # „Temporary failure in name resolution” (EAI_AGAIN) bywa chwilowe (DNS Dockera, wiele zapytań naraz) - krótka przerwa i ponowna próba
                if attempt < 2 and e.reason.errno == socket.EAI_AGAIN:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                host = urllib.parse.urlparse(url).hostname or url
                raise RoutingError(f"nie można znaleźć serwera tras {host} ({e.reason}) - sprawdź DNS i internet w kontenerze albo adres serwera tras "
                                   f"(VALHALLA_URL / ustawienie „Adres Valhalli”)") from e
            raise RoutingError(str(e)) from e
        except (OSError, ValueError) as e:
            raise RoutingError(str(e)) from e


def _groups(points: list[dict]) -> list[list[dict]]:
    """Dzieli punkty na odcinki między kolejnymi punktami 'break' (przez 'through' w środku)."""
    groups, cur = [], [points[0]]
    for p in points[1:]:
        cur.append(p)
        if p.get("type", "break") == "break":
            groups.append(cur)
            cur = [p]
    return groups


def _straight_leg(group: list[dict], speed: float = 65.0) -> Leg:
    km = sum(float(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])) * ROAD_FACTOR
             for a, b in zip(group, group[1:]))
    return Leg(shape=[(q["lat"], q["lon"]) for q in group], km=km, hours=km / speed)


def _same_place(group: list[dict], tol_km: float = 0.05) -> bool:
    """Dwa kolejne przystanki w tym samym miejscu (np. dwa rozładunki w tym samym kodzie): odcinek ma 0 km,
    a silniki tras nie lubią takich zapytań."""
    return len(group) == 2 and float(haversine_km(group[0]["lat"], group[0]["lon"],
                                                   group[1]["lat"], group[1]["lon"])) < tol_km


def _zero_leg(group: list[dict]) -> Leg:
    return Leg(shape=[(g["lat"], g["lon"]) for g in group], km=0.0, hours=0.0)


def _merge(a: Leg, b: Leg) -> Leg:
    return Leg(shape=a.shape + b.shape[1:], km=a.km + b.km, hours=a.hours + b.hours,
               maneuvers=a.maneuvers + b.maneuvers, via_switzerland=a.via_switzerland or b.via_switzerland,
               note=a.note or b.note)


class LRUCache:
    """Słownik z ograniczoną liczbą wpisów (najdawniej używane wypadają) i własną blokadą - pamięć podręczna tras nie
    może rosnąć bez końca w serwerze działającym tygodniami (każda trasa to tysiące punktów)."""

    def __init__(self, maxsize: int):
        self.maxsize = maxsize
        self._d: OrderedDict = OrderedDict()
        self._lock = threading.RLock()

    def get(self, key, default=None):
        with self._lock:
            if key not in self._d:
                return default
            self._d.move_to_end(key)
            return self._d[key]

    def __setitem__(self, key, value) -> None:
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.maxsize:
                self._d.popitem(last=False)

    def __contains__(self, key) -> bool:
        with self._lock:
            return key in self._d

    def __len__(self) -> int:
        return len(self._d)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


_LEG_CACHE = LRUCache(4000)
_NO_EXCLUDE: set = set()      # serwery, które odrzuciły opcję exclude_polygons
_LOCK = threading.Lock()
LEG_WORKERS = 4                                  # tyle odcinków jednej trasy liczymy naraz
def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


_MAX_REQUESTS = _env_int("LTL_ROUTE_CONCURRENCY", 8)      # lokalna Valhalla w Dockerze zniesie więcej niż publiczna
_REQUESTS = threading.BoundedSemaphore(_MAX_REQUESTS)        # łącznie tyle zapytań do serwera tras jednocześnie (domyślnie 8)


def _parse_valhalla_leg(leg: dict) -> Leg:
    shape = decode_polyline(leg["shape"], 6)
    maneuvers = []
    for m in leg.get("maneuvers", []):
        bi, ei = m.get("begin_shape_index", 0), m.get("end_shape_index", 0)
        maneuvers.append({
            "type": m.get("type", 0), "names": m.get("street_names", []), "instruction": m.get("instruction", ""),
            "begin": shape[min(bi, len(shape) - 1)], "end": shape[min(ei, len(shape) - 1)],
        })
    return Leg(shape=shape, km=float(leg["summary"]["length"]), hours=float(leg["summary"]["time"]) / 3600.0,
               maneuvers=maneuvers)


SNAP_RADIUS_M = 2000          # ponowna próba po błędzie: punkt może „przykleić się" do drogi w promieniu 2 km
ROAD_SNAP_RADIUS_M = 5000     # ... a w kolejnej próbie do drogi głównej w promieniu 5 km


def _snapped(payload: dict, radius: int, road_class: str | None = None) -> dict:
    locs = []
    for p in payload["locations"]:
        q = {**p, "radius": radius, "minimum_reachability": 50}
        if road_class:
            q["search_filter"] = {"min_road_class": road_class}
        locs.append(q)
    return {**payload, "locations": locs}


def _post_snap(url: str, payload: dict) -> tuple[dict, str]:
    """POST do Valhalli -> (odpowiedź, uwaga). Gdy serwer nie umie wyznaczyć trasy (HTTP 400, np. 442 „No path could be found":
    punkt leży na drodze zamkniętej dla ciężarówki lub w odciętym kawałku sieci, typowo środek kodu pocztowego na wsi), próbujemy
    po kolei: (1) szersze szukanie drogi (2 km), (2) przyciągnięcie punktów do dróg głównych (min. tertiary, 5 km),
    (3) to samo bez ograniczeń wymiarów i wagi pojazdu. Uwaga opisuje, co pominięto - trafia do użytkownika.
    Udane zapytania i błędy „za długi odcinek" przechodzą bez zmian."""
    try:
        return _post(url, payload), ""
    except RoutingHTTPError as e:
        if e.too_long or any(w in str(e).lower() for w in ("exclude", "polygon")):
            raise
        first = e
    truck = payload.get("costing_options", {}).get("truck", {})
    lite = {**payload, "costing_options": {"truck": {"hazmat": truck.get("hazmat", False)}}}
    for body, note in ((_snapped(payload, SNAP_RADIUS_M), ""),
                       (_snapped(payload, ROAD_SNAP_RADIUS_M, "tertiary"), "punkty przyciągnięte do dróg głównych"),
                       (_snapped(lite, ROAD_SNAP_RADIUS_M, "tertiary"), "punkty przyciągnięte do dróg głównych, bez ograniczeń wymiarów i wagi pojazdu")):
        try:
            return _post(url, body), note
        except RoutingHTTPError as e:
            if e.too_long:
                raise
    raise first


def _valhalla_request(group, truck, base_url, exclude_ch: bool = False) -> Leg:
    payload = {
        "locations": [{"lat": p["lat"], "lon": p["lon"], "type": "break" if i in (0, len(group) - 1) else "through"}
                      for i, p in enumerate(group)],
        "costing": "truck",
        "costing_options": {"truck": {
            "weight": truck.gross_weight_t, "axle_load": truck.axle_load_t, "height": truck.height_m,
            "width": truck.width_m, "length": truck.length_m, "hazmat": truck.hazmat,
        }},
        "directions_options": {"units": "kilometers"},
    }
    url = base_url.rstrip("/") + "/route"
    use_exclude = exclude_ch and base_url not in _NO_EXCLUDE
    try:
        data, note = _post_snap(url, {**payload, "exclude_polygons": switzerland_exclusion_polygon()} if use_exclude else payload)
    except RoutingHTTPError as e:
        if not use_exclude or e.too_long:
            raise
        if any(w in str(e).lower() for w in ("exclude", "polygon")):
            _NO_EXCLUDE.add(base_url)       # serwer nie obsługuje wyłączania obszarów
        data, note = _post_snap(url, payload)      # ponów bez wyłączenia (Szwajcarię wykryjemy i ominiemy objazdem)
    try:
        legs = [_parse_valhalla_leg(leg) for leg in data["trip"]["legs"]]
    except (KeyError, TypeError) as e:
        raise RoutingError(f"nieoczekiwana odpowiedź Valhalla: {str(data)[:200]}") from e
    out = legs[0]
    for extra in legs[1:]:
        out = _merge(out, extra)
    out.note = note
    return out


def _valhalla_leg(group, truck, base_url, exclude_ch: bool = False, depth: int = 0) -> Leg:
    """Jeden odcinek; gdy przekracza limit serwera (publiczny Valhalla: 1500 km), dzielony na połowy.

    Punkt podziału: środkowy punkt pośredni (via) odcinka albo punkt na linii prostej
    (serwer przyciąga go do najbliższej drogi; kilka prób, gdy trafi w morze / bezdroża).
    """
    try:
        return _valhalla_request(group, truck, base_url, exclude_ch)
    except RoutingHTTPError as e:
        if not e.too_long or depth >= 3:
            raise
        first_err = e
    if len(group) > 2:
        i = len(group) // 2
        splits = [(group[: i + 1], group[i:])]
    else:
        a, b = group
        splits = []
        for f in (0.5, 0.42, 0.58, 0.34, 0.66):
            mid = {"lat": a["lat"] + (b["lat"] - a["lat"]) * f, "lon": a["lon"] + (b["lon"] - a["lon"]) * f}
            splits.append(([a, mid], [mid, b]))
    for left, right in splits:
        try:
            return _merge(_valhalla_leg(left, truck, base_url, exclude_ch, depth + 1),
                          _valhalla_leg(right, truck, base_url, exclude_ch, depth + 1))
        except RoutingHTTPError:
            continue
    raise first_err


def _endpoints_in_ch(group: list[dict]) -> bool:
    """Załadunek lub rozładunek w Szwajcarii jest dozwolony - tylko tranzyt przez nią jest omijany."""
    ends = [group[0], group[-1]]
    return bool(in_switzerland([e["lat"] for e in ends], [e["lon"] for e in ends]).any())


def _avoid_switzerland(group: list[dict], leg: Leg, route_fn) -> Leg:
    """Gdy odcinek przechodzi przez Szwajcarię: próbuje objazdu przez punkty pośrednie (Lyon, Mediolan,
    Monachium…) i wybiera najkrótszy wariant bez Szwajcarii. Nie udało się -> oznacza odcinek ostrzeżeniem."""
    if len(group) == 2:
        best = None
        for _, lat, lon in detour_candidates(group[0], group[1]):
            via = {"lat": lat, "lon": lon}
            try:
                cand = _merge(route_fn([group[0], via]), route_fn([via, group[1]]))
            except RoutingHTTPError:
                continue
            if not shape_in_switzerland(cand.shape) and (best is None or cand.km < best.km):
                best = cand
        if best is not None:
            return best
    leg.via_switzerland = True
    return leg


_INFLIGHT: dict = {}


def _cached(key, fn):
    """Pamięć podręczna odcinków. Gdy kilka wątków prosi naraz o ten sam odcinek (np. kandydaci wariantów mają wspólny
    fragment trasy), liczy go jeden, a reszta czeka na jego wynik - zamiast wysyłać to samo zapytanie wielokrotnie."""
    with _LOCK:
        hit = _LEG_CACHE.get(key)
        if hit is not None:
            return hit
        fut = _INFLIGHT.get(key)
        owner = fut is None
        if owner:
            fut = _INFLIGHT[key] = Future()
    if not owner:
        return fut.result()
    try:
        val = fn()
    except BaseException as e:
        fut.set_exception(e)
        raise
    else:
        with _LOCK:
            _LEG_CACHE[key] = val
        fut.set_result(val)
        return val
    finally:
        with _LOCK:
            _INFLIGHT.pop(key, None)


def _leg_key(kind, base, truck, opts, group):
    return (kind, base, truck, opts, tuple((round(p["lat"], 5), round(p["lon"], 5)) for p in group))


def route_valhalla(points: list[dict], truck: TruckProfile, base_url: str = VALHALLA_URL,
                   avg_speed_kmh: float = 65.0, opts: RouteOptions = RouteOptions()) -> RouteResult:
    """points: [{'lat', 'lon', 'type': 'break'|'through'}]. Każdy odcinek liczony osobno
    (limit serwera dotyczy jednego zapytania); odcinek, którego nie da się wyznaczyć, jest linią prostą.
    Odcinki, których nie ma jeszcze w pamięci podręcznej, są wyznaczane równolegle."""
    groups = _groups(points)

    def leg_for(group):
        def build(group=group):
            if _same_place(group):
                return _zero_leg(group)
            avoid = opts.avoid_switzerland and not _endpoints_in_ch(group)
            leg = _valhalla_leg(group, truck, base_url, avoid)
            if avoid and shape_in_switzerland(leg.shape):
                leg = _avoid_switzerland(group, leg, lambda g: _valhalla_leg(g, truck, base_url, True))
            return leg
        try:
            return _cached(_leg_key("valhalla", base_url, truck, opts, group), build)
        except RoutingHTTPError as e:
            return e                               # zamienimy na linię prostą (jak dotąd); inne błędy lecą wyżej

    with _LOCK:
        todo = [g for g in groups if _leg_key("valhalla", base_url, truck, opts, g) not in _LEG_CACHE]
    if len(todo) > 1:
        with ThreadPoolExecutor(max_workers=min(LEG_WORKERS, len(todo))) as pool:
            results = list(pool.map(leg_for, groups))
    else:
        results = [leg_for(g) for g in groups]
    legs, failed, errors = [], [], []
    for i, (group, res) in enumerate(zip(groups, results)):
        if isinstance(res, RoutingHTTPError):
            legs.append(_straight_leg(group, avg_speed_kmh))
            failed.append(i)
            errors.append(f"odcinek {i + 1}: {res}")
        else:
            legs.append(res)
    if len(failed) == len(legs):
        return RouteResult(legs=legs, provider="linia prosta ×1,3 (brak routingu)", is_real=False,
                           error="; ".join(errors), straight_legs=failed)
    return RouteResult(legs=legs, provider="Valhalla (truck)", is_real=not failed,
                       error="; ".join(errors), straight_legs=failed)


def _ors_request(g, truck, api_key) -> Leg:
    payload = {
        "coordinates": [[p["lon"], p["lat"]] for p in g],
        "units": "km",
        "options": {"profile_params": {"restrictions": {
            "weight": truck.gross_weight_t, "axleload": truck.axle_load_t, "height": truck.height_m,
            "width": truck.width_m, "length": truck.length_m}}},
    }
    data = _post(f"{ORS_URL}/v2/directions/driving-hgv", payload, {"Authorization": api_key})
    try:
        r = data["routes"][0]
        return Leg(shape=decode_polyline(r["geometry"], 5), km=float(r["summary"]["distance"]),
                   hours=float(r["summary"]["duration"]) / 3600.0)
    except (KeyError, IndexError, TypeError) as e:
        raise RoutingError(f"nieoczekiwana odpowiedź ORS: {e}") from e


def route_ors(points: list[dict], truck: TruckProfile, api_key: str, avg_speed_kmh: float = 65.0,
              opts: RouteOptions = RouteOptions()) -> RouteResult:
    """OpenRouteService driving-hgv. Odcinki liczone osobno dla kolejnych punktów 'break'."""
    legs, failed, errors = [], [], []
    for i, g in enumerate(_groups(points)):
        def build(g=g):
            if _same_place(g):
                return _zero_leg(g)
            leg = _ors_request(g, truck, api_key)
            if opts.avoid_switzerland and not _endpoints_in_ch(g) and shape_in_switzerland(leg.shape):
                leg = _avoid_switzerland(g, leg, lambda grp: _ors_request(grp, truck, api_key))
            return leg
        try:
            legs.append(_cached(_leg_key("ors", "", truck, opts, g), build))
        except RoutingHTTPError as e:
            legs.append(_straight_leg(g, avg_speed_kmh))
            failed.append(i)
            errors.append(f"odcinek {i + 1}: {e}")
    if len(failed) == len(legs):
        return RouteResult(legs=legs, provider="linia prosta ×1,3 (brak routingu)", is_real=False,
                           error="; ".join(errors), straight_legs=failed)
    return RouteResult(legs=legs, provider="OpenRouteService (HGV)", is_real=not failed,
                       error="; ".join(errors), straight_legs=failed)


def route_straight(points: list[dict], avg_speed_kmh: float = 65.0, error: str = "") -> RouteResult:
    """Fallback: linie proste, długość = haversine * 1.3 (trasa orientacyjna, nie po drogach)."""
    legs = [_straight_leg(g, avg_speed_kmh) for g in _groups(points)]
    return RouteResult(legs=legs, provider="linia prosta ×1,3 (brak routingu)", is_real=False, error=error,
                       straight_legs=list(range(len(legs))))


def compute_route(points: list[dict], truck: TruckProfile, provider: str = "valhalla",
                  ors_key: str = "", valhalla_url: str = VALHALLA_URL,
                  avg_speed_kmh: float = 65.0, opts: RouteOptions = RouteOptions()) -> RouteResult:
    """Liczy trasę wybranym dostawcą; przy błędzie zwraca fallback z opisem błędu."""
    try:
        if provider == "ors":
            if not ors_key:
                raise RoutingError("brak klucza API OpenRouteService")
            return route_ors(points, truck, ors_key, avg_speed_kmh, opts)
        if provider == "valhalla":
            return route_valhalla(points, truck, valhalla_url, avg_speed_kmh, opts)
    except RoutingError as e:
        return route_straight(points, avg_speed_kmh, error=str(e))
    return route_straight(points, avg_speed_kmh)
