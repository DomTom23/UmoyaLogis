"""Podział kilometrów trasy na kraje (do myta i paliwa liczonych wg kraju).

Kraj punktu odczytujemy z siatki Europy (``ltl/data/country_grid.npz``, budowa: ``scripts/build_country_grid.py``; źródło GeoNames, CC BY 4.0),
a kilometry z kształtu odcinków trasy: kształt dzielimy na kawałki po kilka km, każdy dostaje kraj swojego środka, a suma kawałków kraju jest skalowana do
kilometrów odcinka z serwera tras (kształt i km serwera różnią się o drobne ułamki). Granica siatki przebiega w połowie między miejscowościami po obu
stronach, więc błąd to kilka km na przekroczenie - dla kosztów w zupełności wystarczy. Punkty poza siatką (``UNKNOWN``) dostają stawki domyślne."""
from __future__ import annotations

from pathlib import Path

import numpy as np

UNKNOWN = "??"
STEP_KM = 4.0                      # kawałki kształtu dłuższe niż to są dzielone, żeby długi prosty odcinek (np. prom) nie dostał jednego kraju
_GRID = Path(__file__).resolve().parent / "data" / "country_grid.npz"
_data: dict | None = None


def _load() -> dict:
    global _data
    if _data is None:
        z = np.load(_GRID)
        lat0, lat1, lon0, lon1, res = (float(x) for x in z["bounds"])
        _data = {"grid": z["grid"], "codes": [str(c) for c in z["codes"]], "lat0": lat0, "lon0": lon0, "res": res}
    return _data


def countries_at(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Kody krajów (tablica tekstów) dla tablic współrzędnych; poza siatką ``UNKNOWN``."""
    d = _load()
    grid, codes = d["grid"], np.array(d["codes"] + [UNKNOWN])
    i = np.floor((np.asarray(lat, dtype=float) - d["lat0"]) / d["res"]).astype(int)
    j = np.floor((np.asarray(lon, dtype=float) - d["lon0"]) / d["res"]).astype(int)
    ok = (i >= 0) & (i < grid.shape[0]) & (j >= 0) & (j < grid.shape[1])
    idx = np.where(ok, grid[np.clip(i, 0, grid.shape[0] - 1), np.clip(j, 0, grid.shape[1] - 1)], len(codes) - 1)
    return codes[idx]


def country_at(lat: float, lon: float) -> str:
    return str(countries_at(np.array([lat]), np.array([lon]))[0])


def _haversine(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    la1, lo1, la2, lo2 = (np.radians(x) for x in (a[:, 0], a[:, 1], b[:, 0], b[:, 1]))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def shape_km_by_country(shape: list, km: float) -> dict[str, float]:
    """{kraj: km} dla jednego odcinka: ``shape`` = [(lat, lon), ...], ``km`` = długość z serwera tras (suma wyniku = ``km``)."""
    pts = np.asarray(shape, dtype=float).reshape(-1, 2) if shape else np.empty((0, 2))
    if len(pts) < 2 or km <= 0:
        return {UNKNOWN: float(km)} if km > 0 else {}
    a, b = pts[:-1], pts[1:]
    seg = _haversine(a, b)
    if seg.sum() <= 0:
        return {country_at(*pts[0]): float(km)}
    parts = np.maximum(1, np.ceil(seg / STEP_KM)).astype(int)
    rep = np.repeat(np.arange(len(seg)), parts)
    pos = (np.arange(len(rep)) - np.repeat(np.cumsum(parts) - parts, parts) + 0.5) / parts[rep]       # środek każdego kawałka odcinka (0..1)
    mid = a[rep] + (b[rep] - a[rep]) * pos[:, None]
    length = seg[rep] / parts[rep]
    cc = countries_at(mid[:, 0], mid[:, 1])
    out: dict[str, float] = {}
    for c in np.unique(cc):
        out[str(c)] = float(length[cc == c].sum())
    scale = km / sum(out.values())
    return {c: v * scale for c, v in out.items()}


def route_km_by_country(route) -> dict[str, float]:
    """{kraj: km} całej trasy (``RouteResult``) - suma z odcinków; kolejność od kraju z największą liczbą km."""
    out: dict[str, float] = {}
    for leg in route.legs:
        for c, v in shape_km_by_country(leg.shape, leg.km).items():
            out[c] = out.get(c, 0.0) + v
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
