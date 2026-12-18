"""Kursy walut z NBP: tabela A (kursy średnie, https://api.nbp.pl) przelicza się na ustawienia wspólne ``s_pln`` (PLN za 1 EUR), ``s_gbp`` (EUR za 1 GBP) i ``s_chf`` (EUR za 1 CHF).

Aktualizacja idzie co 12 godzin (``FxUpdater``, wątek w procesie API), a „Pobierz teraz” w ustawieniach robi to od ręki. Kursy zmieniają **tylko ustawienia**: zakończone trasy mają w migawce
archiwum liczby z chwili zatwierdzenia (ceny zleceń w trasach to EUR zapisane przy dodaniu, więc późniejsza zmiana kursu ich nie rusza), a Symulator przelicza po bieżących kursach
wyłącznie oferty, które nie są jeszcze w trasach. Bez internetu (albo przy błędzie NBP) zostają poprzednie kursy i ponowna próba po 15 minutach.

Zmienne środowiskowe: ``LTL_NBP=0`` wyłącza wątek (testy), ``LTL_NBP_URL`` podmienia adres (testy z atrapą serwera).
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

from .settings import SPEC, load_global

NBP_URL = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
INTERVAL_S = 12 * 3600                 # co ile odświeżamy kursy
RETRY_S = 15 * 60                      # po nieudanej próbie
START_DELAY_S = 5                    # po starcie procesu pierwsze sprawdzenie dopiero po chwili
MIN_MANUAL_S = 30                    # najkrótszy odstęp między ręcznymi odświeżeniami
TICK_S = 300                           # jak często wątek sprawdza, czy kursy są do odświeżenia
META_KEY = "fx_nbp"
FX_KEYS = ("s_pln", "s_gbp", "s_chf")  # ustawienia, które aktualizuje NBP
_lock = threading.Lock()


class FxError(Exception):
    """Nie udało się pobrać albo odczytać kursów (komunikat po polsku, pokazywany w ustawieniach)."""


def url() -> str:
    return os.environ.get("LTL_NBP_URL") or NBP_URL


def parse_table(data) -> dict:
    """Odpowiedź NBP (lista z jedną tabelą A) -> ``{table, date, pln, gbp, chf}``: PLN za 1 EUR oraz EUR za 1 GBP i 1 CHF (kursy średnie, 4 miejsca po przecinku).
    Waluty w tabeli A są w PLN za jednostkę, więc EUR/GBP = kurs GBP / kurs EUR."""
    try:
        t = data[0] if isinstance(data, list) else data
        mid = {r["code"]: float(r["mid"]) for r in t["rates"] if r.get("code") in ("EUR", "GBP", "CHF")}
        eur, gbp, chf = mid["EUR"], mid["GBP"], mid["CHF"]
        out = {"table": str(t.get("no") or ""), "date": str(t.get("effectiveDate") or ""),
               "pln": round(eur, 4), "gbp": round(gbp / eur, 4), "chf": round(chf / eur, 4)}
    except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError) as e:
        raise FxError(f"Nieoczekiwana odpowiedź NBP ({type(e).__name__}).") from e
    for key, field in zip(FX_KEYS, ("pln", "gbp", "chf")):
        lo, hi = SPEC[key][2], SPEC[key][3]
        if not lo <= out[field] <= hi:
            raise FxError(f"Kurs {field.upper()} z NBP ({out[field]}) jest poza dopuszczalnym zakresem {lo}-{hi} - zostają dotychczasowe kursy.")
    return out


def fetch_table(timeout: float = 10.0) -> dict:
    """Pobiera aktualną tabelę A z NBP (bez danych osobowych; zwykłe zapytanie GET)."""
    req = urllib.request.Request(url(), headers={"Accept": "application/json", "User-Agent": "umoyalogis-fx"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:                     # noqa: S310 - adres stały (https) albo z zmiennej środowiskowej testów
            return parse_table(json.loads(r.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        raise FxError(f"NBP odpowiedział błędem HTTP {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FxError(f"Nie udało się połączyć z NBP ({getattr(e, 'reason', e)}).") from e
    except ValueError as e:
        raise FxError("NBP zwrócił nieczytelną odpowiedź.") from e


def _get(store) -> dict:
    with store._conn() as c:
        row = c.execute("SELECT value FROM meta WHERE key=?", (META_KEY,)).fetchone()
    try:
        return json.loads(row[0]) if row else {}
    except ValueError:
        return {}


def _put(store, data: dict) -> None:
    with store._conn() as c:
        c.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (META_KEY, json.dumps(data, ensure_ascii=False)))


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else None


def due(meta: dict, now: float) -> bool:
    """Czy trzeba odświeżyć: ostatni udany odczyt starszy niż 12 h (albo brak), a ostatnia próba - starsza niż 15 minut."""
    if now - float(meta.get("try_at") or 0) < RETRY_S and meta.get("error"):
        return False
    return now - float(meta.get("ok_at") or 0) >= INTERVAL_S


def refresh(store, *, force: bool = False, now: float | None = None, fetch=None) -> dict:
    """Odświeża kursy, jeśli są włączone (``s_fxauto``) i minęło 12 godzin (albo ``force``). Zapisuje je w ustawieniach wspólnych tylko wtedy, gdy się zmieniły
    (zmiana unieważnia pamięć wyników, więc bez potrzeby nie ruszamy ustawień). Zwraca stan jak ``status``."""
    now = time.time() if now is None else now
    with _lock:
        vals = load_global(store)
        meta = _get(store)
        if not vals.get("s_fxauto") or not (force or due(meta, now)):
            return status(store, now)
        if force and now - float(meta.get("try_at") or 0) < MIN_MANUAL_S:          # „Pobierz teraz” klikane w kółko nie męczy NBP
            return status(store, now)
        try:
            rates = (fetch or fetch_table)()
        except FxError as e:
            _put(store, {**meta, "try_at": now, "error": str(e)})
            return status(store, now)
        glob = load_global(store)
        new = {**glob, "s_pln": rates["pln"], "s_gbp": rates["gbp"], "s_chf": rates["chf"]}
        changed = any(glob.get(k) != new[k] for k in FX_KEYS)
        if changed:
            store.save_global_settings(new)
        _put(store, {"ok_at": now, "try_at": now, "error": "", "table": rates["table"], "date": rates["date"], "pln": rates["pln"], "gbp": rates["gbp"], "chf": rates["chf"],
                     "changed_at": now if changed else meta.get("changed_at")})
        return status(store, now)


def status(store, now: float | None = None) -> dict:
    """Stan kursów dla interfejsu: czy aktualizacja jest włączona, skąd są bieżące kursy, kiedy była ostatnia udana aktualizacja i kiedy będzie następna."""
    now = time.time() if now is None else now
    vals = load_global(store)
    meta = _get(store)
    auto = bool(vals.get("s_fxauto"))
    nxt = None
    if auto:
        nxt = float(meta.get("ok_at") or 0) + INTERVAL_S if meta.get("ok_at") else now
        if meta.get("error"):
            nxt = max(nxt, float(meta.get("try_at") or 0) + RETRY_S)
        nxt = max(nxt, now)
    return {"auto": auto, "source": "NBP (tabela A, kursy średnie)", "table": meta.get("table") or "", "date": meta.get("date") or "",
            "ok_at": _iso(meta.get("ok_at")), "next_at": _iso(nxt), "error": meta.get("error") or "",
            "rates": {"pln": vals["s_pln"], "gbp": vals["s_gbp"], "chf": vals["s_chf"]},
            "from_nbp": bool(meta.get("ok_at")) and all(abs(float(meta.get(k) or 0) - float(vals[s]) ) < 1e-9 for k, s in (("pln", "s_pln"), ("gbp", "s_gbp"), ("chf", "s_chf")))}


def source_label(store) -> str:
    """Skąd są bieżące kursy (do archiwum zakończonej trasy): „NBP 246/A/NBP/2026 z 2026-12-18” albo „ręcznie”."""
    st = status(store)
    return f"NBP {st['table']} z {st['date']}" if st["from_nbp"] and st["table"] else "ręcznie"


class FxUpdater(threading.Thread):
    """Wątek tła procesu API: co 5 minut sprawdza, czy kursy są do odświeżenia (``refresh``). Błędy sieci nie zatrzymują wątku."""

    def __init__(self, get_store, tick: float = TICK_S):
        super().__init__(name="fx-updater", daemon=True)
        self._get_store, self._tick, self._stop_evt = get_store, tick, threading.Event()

    def run(self) -> None:
        self._stop_evt.wait(START_DELAY_S)                      # krótko po starcie, żeby nie dokładać pracy przy uruchamianiu
        while not self._stop_evt.is_set():
            try:
                refresh(self._get_store())
            except Exception:                                   # noqa: BLE001 - wątek tła nie może paść od jednego błędu
                pass
            self._stop_evt.wait(self._tick)

    def stop(self) -> None:
        self._stop_evt.set()


def start_updater(get_store) -> FxUpdater | None:
    """Uruchamia wątek aktualizacji (chyba że ``LTL_NBP=0``)."""
    if os.environ.get("LTL_NBP", "1") == "0":
        return None
    t = FxUpdater(get_store)
    t.start()
    return t
