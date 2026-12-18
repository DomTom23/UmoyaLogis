"""Kursy walut z NBP (ltl/nbp.py): odczyt tabeli A, przeliczenie na ustawienia (PLN za EUR, EUR za GBP i CHF), 12-godzinny interwał, błędy sieci, ręczne kursy
i zakończone trasy, które po zmianie kursów zostają bez zmian."""
import time

import pytest

from ltl import nbp
from ltl.settings import load_global
from ltl.storage import Store

TABLE = [{"table": "A", "no": "246/A/NBP/2026", "effectiveDate": "2026-12-18",
          "rates": [{"currency": "dolar amerykański", "code": "USD", "mid": 4.1458}, {"currency": "euro", "code": "EUR", "mid": 4.447},
                    {"currency": "frank szwajcarski", "code": "CHF", "mid": 4.7825}, {"currency": "funt szterling", "code": "GBP", "mid": 5.3045}]}]


def fetcher(counter, table=TABLE):
    def f():
        counter.append(1)
        return nbp.parse_table(table)
    return f


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "t.db"))


def test_table_a_becomes_pln_per_eur_and_eur_per_gbp_and_chf():
    r = nbp.parse_table(TABLE)
    assert r["table"] == "246/A/NBP/2026" and r["date"] == "2026-12-18"
    assert r["pln"] == 4.447 and r["gbp"] == round(5.3045 / 4.447, 4) == 1.1928 and r["chf"] == round(4.7825 / 4.447, 4)      # waluty w tabeli A są w PLN za jednostkę


def test_unreadable_or_absurd_tables_are_rejected_so_the_old_rates_stay():
    for bad in (None, [], {}, [{"rates": []}], [{"rates": [{"code": "EUR", "mid": "x"}]}]):
        with pytest.raises(nbp.FxError):
            nbp.parse_table(bad)
    absurd = [{"no": "1", "effectiveDate": "2026-12-18", "rates": [{"code": "EUR", "mid": 40.0}, {"code": "GBP", "mid": 5.0}, {"code": "CHF", "mid": 4.0}]}]
    with pytest.raises(nbp.FxError, match="poza dopuszczalnym zakresem"):
        nbp.parse_table(absurd)


def test_refresh_saves_rates_once_per_twelve_hours_and_only_when_they_change(store):
    t0, calls = 1_800_000_000.0, []
    before = load_global(store)
    assert before["s_fxauto"] is True and before["s_pln"] == 4.25                                 # domyślnie kursy z NBP
    rev0 = store.global_settings_rev()
    st = nbp.refresh(store, now=t0, fetch=fetcher(calls))
    g = load_global(store)
    assert (g["s_pln"], g["s_gbp"], g["s_chf"]) == (4.447, 1.1928, round(4.7825 / 4.447, 4)) and len(calls) == 1
    assert st["table"] == "246/A/NBP/2026" and st["date"] == "2026-12-18" and st["from_nbp"] and st["error"] == "" and st["auto"]
    rev1 = store.global_settings_rev()
    assert rev1 != rev0
    nbp.refresh(store, now=t0 + 11 * 3600, fetch=fetcher(calls))                                  # przed upływem 12 godzin nie pytamy NBP
    assert len(calls) == 1
    nbp.refresh(store, now=t0 + 12 * 3600 + 1, fetch=fetcher(calls))                              # po 12 godzinach pytamy, ale te same kursy nie ruszają ustawień
    assert len(calls) == 2 and store.global_settings_rev() == rev1
    nxt = nbp.status(store, now=t0 + 12 * 3600 + 2)
    assert nxt["next_at"] > nxt["ok_at"]


def test_network_error_keeps_the_old_rates_and_retries_after_fifteen_minutes(store):
    t0, calls = 1_800_000_000.0, []
    nbp.refresh(store, now=t0, fetch=fetcher(calls))
    good = load_global(store)["s_pln"]

    def down():
        calls.append("x")
        raise nbp.FxError("Nie udało się połączyć z NBP (brak internetu).")
    st = nbp.refresh(store, now=t0 + 13 * 3600, fetch=down)
    assert load_global(store)["s_pln"] == good and "brak internetu" in st["error"] and calls.count("x") == 1
    nbp.refresh(store, now=t0 + 13 * 3600 + 600, fetch=down)                                       # 10 minut po błędzie: jeszcze nie
    assert calls.count("x") == 1
    nbp.refresh(store, now=t0 + 13 * 3600 + 901, fetch=fetcher(calls))                              # 15 minut po błędzie: ponowna próba, tym razem udana
    assert nbp.status(store)["error"] == "" and calls.count("x") == 1 and len(calls) == 3


def test_manual_rates_are_left_alone_when_the_automatic_update_is_off(store):
    glob = load_global(store)
    store.save_global_settings({**glob, "s_fxauto": False, "s_pln": 4.11})
    calls = []
    st = nbp.refresh(store, now=1_800_000_000.0, fetch=fetcher(calls))
    assert calls == [] and load_global(store)["s_pln"] == 4.11 and st["auto"] is False and st["next_at"] is None
    st = nbp.refresh(store, force=True, now=1_800_000_000.0, fetch=fetcher(calls))                  # nawet „pobierz teraz” nie nadpisuje ręcznych kursów
    assert calls == [] and load_global(store)["s_pln"] == 4.11 and nbp.source_label(store) == "ręcznie"


def test_manual_refresh_is_not_hammering_nbp_and_labels_the_source(store):
    t0, calls = 1_800_000_000.0, []
    nbp.refresh(store, force=True, now=t0, fetch=fetcher(calls))
    nbp.refresh(store, force=True, now=t0 + 5, fetch=fetcher(calls))                                # druga prośba po 5 s jest pomijana
    assert len(calls) == 1 and nbp.source_label(store) == "NBP 246/A/NBP/2026 z 2026-12-18"
    store.save_global_settings({**load_global(store), "s_pln": 4.3})                                # ktoś wpisał kurs ręcznie: źródło przestaje być NBP
    assert nbp.source_label(store) == "ręcznie"


def test_updater_thread_ticks_and_survives_errors(store, monkeypatch):
    seen = []

    def boom(s):
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("awaria")                                                           # jeden błąd nie zatrzymuje wątku
    monkeypatch.setattr(nbp, "refresh", boom)
    monkeypatch.setattr(nbp, "START_DELAY_S", 0)
    t = nbp.FxUpdater(lambda: store, tick=0.02)
    t.start()
    deadline = time.time() + 3
    while len(seen) < 3 and time.time() < deadline:
        time.sleep(0.02)
    t.stop()
    t.join(2)
    assert len(seen) >= 3 and not t.is_alive()


def test_updater_can_be_switched_off_for_tests(monkeypatch):
    monkeypatch.setenv("LTL_NBP", "0")
    assert nbp.start_updater(lambda: None) is None
