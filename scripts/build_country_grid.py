"""Buduje siatkę krajów Europy (``ltl/data/country_grid.npz``) do podziału kilometrów trasy na kraje (myto i paliwo per kraj).

Źródło: lista miejscowości GeoNames (cities1000, CC BY 4.0; plik ``rg_cities1000.csv`` z pakietu ``reverse_geocoder``). Każda komórka siatki
dostaje kraj najbliższej miejscowości, więc granica przebiega w połowie między miejscowościami po obu jej stronach (błąd rzędu kilku km - dla podziału
kilometrów trasy wystarczy). Skrypt jest jednorazowy (wymaga scipy; sama aplikacja potrzebuje tylko numpy):

    python scripts/build_country_grid.py sciezka/rg_cities1000.csv
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

LAT0, LAT1, LON0, LON1, RES = 33.0, 72.0, -25.0, 45.0, 0.05      # zakres siatki i rozdzielczość w stopniach (ok. 3,5-5,5 km)
OUT = Path(__file__).resolve().parent.parent / "ltl" / "data" / "country_grid.npz"


def xyz(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    la, lo = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def main(path: str) -> None:
    lat, lon, cc = [], [], []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            la, lo = float(r["lat"]), float(r["lon"])
            if LAT0 - 3 <= la <= LAT1 + 3 and LON0 - 3 <= lo <= LON1 + 3 and r["cc"]:
                lat.append(la); lon.append(lo); cc.append(r["cc"])
    codes = sorted(set(cc))
    idx = {c: i for i, c in enumerate(codes)}
    ids = np.array([idx[c] for c in cc], dtype=np.uint8)
    tree = cKDTree(xyz(np.array(lat), np.array(lon)))
    lats = LAT0 + (np.arange(int(round((LAT1 - LAT0) / RES))) + 0.5) * RES
    lons = LON0 + (np.arange(int(round((LON1 - LON0) / RES))) + 0.5) * RES
    grid = np.empty((len(lats), len(lons)), dtype=np.uint8)
    for i, la in enumerate(lats):                                    # wiersz po wierszu (pamięć)
        _, j = tree.query(xyz(np.full(len(lons), la), lons))
        grid[i] = ids[j]
    OUT.parent.mkdir(exist_ok=True)
    np.savez_compressed(OUT, grid=grid, codes=np.array(codes), bounds=np.array([LAT0, LAT1, LON0, LON1, RES]))
    print(f"{len(cc)} miejscowości, {len(codes)} krajów, siatka {grid.shape}, plik {OUT.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main(sys.argv[1])
