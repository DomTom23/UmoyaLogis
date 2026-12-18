"""Geokoder do testów parytetu Streamlit <-> React: bez internetu, ale z różnymi, powtarzalnymi współrzędnymi (środek kraju + przesunięcie z kodu pocztowego),
żeby odległości, trasy i warianty były realne. Używają go oba interfejsy, więc różnice w wynikach mogą pochodzić tylko z logiki interfejsów."""
from __future__ import annotations

import hashlib

CENTERS = {"DE": (51.0, 10.0), "FR": (46.5, 2.5), "PL": (52.0, 19.5), "GB": (53.0, -1.5), "IT": (43.0, 12.0), "NL": (52.2, 5.5), "BE": (50.6, 4.6),
           "CH": (46.8, 8.2), "AT": (47.5, 14.0), "ES": (40.0, -3.5), "CZ": (49.8, 15.5), "DK": (56.0, 10.0), "SE": (60.0, 15.0), "PT": (39.5, -8.0),
           "SK": (48.7, 19.5), "HU": (47.2, 19.5), "SI": (46.1, 14.8), "LT": (55.2, 23.9), "LV": (56.9, 24.6), "RO": (45.9, 25.0), "LU": (49.8, 6.1)}


class DeterministicGeo:
    def __init__(self, online=False):
        self.online = online
        self.cache_report = {"dropped": 0, "fixed": 0}
        self.db = type("Db", (), {"stats": staticmethod(lambda: {"total": 5, "countries": {"DE": 2}, "built": "2026-12-01"})})()

    def prefetch(self, pairs, progress=None):
        return {"missing": 0}

    def locate(self, country, postal, city="", trace=None):
        if trace is not None:
            trace.append(f"sprawdzam {country} {postal}")
        lat0, lon0 = CENTERS.get(str(country).upper(), (50.0, 10.0))
        h = int(hashlib.sha1(f"{str(country).upper()}|{str(postal).strip().lower()}".encode()).hexdigest()[:10], 16)
        return round(lat0 + ((h % 400) - 200) / 100, 4), round(lon0 + (((h >> 12) % 400) - 200) / 100, 4), "baza"

    def save(self):
        pass

    def reset_failures(self):
        pass

    def set_manual(self, country, postal, lat, lon):
        pass
