"""Edycje zleceń w Kalkulatorze zapisują się na stałe także na liście zleceń (pula „Zlecenia z wyszukiwania” i wczytane oferty Symulatora)."""
import re

from tests.e2e.conftest import poll
from tests.e2e.test_offers_compare import seed_pool


def _seed_workspace(s):
    from ltl.storage import Store
    base = dict(source="Timocom", client="Klient", start_postal="20095", end_postal="75001", ldm=3.0, weight_t=4.0, load_date="2026-12-10",
                unload_date="2026-12-12", distance_km=None, load_type="LTL", status="OK", defaults_used="")
    rows = [dict(base, id="P1", start_country="DE", end_country="FR", price_eur=900.0),
            dict(base, id="P2", start_country="DE", end_country="FR", price_eur=400.0, ldm=9.0),
            dict(base, id="P3", start_country="PL", start_postal="00-001", end_country="DE", end_postal="10115", price_eur=1200.0)]
    Store(s.db).save_sim_workspace("Domyślny", {"base": rows, "removed": [], "banned": [], "sources": [], "reparsable": True, "fx": None,
                                                 "points": [], "startManual": False, "startAt": ""})


def test_price_and_client_edited_in_a_route_are_saved_on_the_order_list_too(make_stack, page):
    s = make_stack()
    seed_pool(s)
    _seed_workspace(s)
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    n_before = len(s.fleet()[-1]["children"])
    page.locator(".offers-grid tbody tr").filter(has_text="P1").get_by_role("button", name="Dodaj").click()
    assert poll(lambda: len(s.fleet()[-1]["children"]) == n_before + 1)
    page.get_by_role("button", name="Lista", exact=True).click()                                   # edycja w tabeli tras: cena i zleceniodawca
    row = page.locator("tr.row-child").filter(has_text="P1")
    row.locator("td").nth(5).locator(".editable").first.click()
    page.locator(".cell-input").fill("1300")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[-1]["children"][-1]["Frachty (€)"] == 1300)
    row = page.locator("tr.row-child").filter(has_text="P1")
    row.locator("td").nth(3).locator(".editable").click()
    page.locator(".cell-input").fill("Nowa Spedycja")
    page.keyboard.press("Enter")
    assert poll(lambda: s.fleet()[-1]["children"][-1]["Zleceniodawca"] == "Nowa Spedycja")
    # lista zleceń (pula) i wczytane oferty Symulatora mają te same wartości - na stałe
    assert poll(lambda: next(r for r in s.api("/api/pool")["orders"] if r["id"] == "P1")["price_used_eur"] == 1300)
    pool_row = next(r for r in s.api("/api/pool")["orders"] if r["id"] == "P1")
    assert pool_row["client"] == "Nowa Spedycja" and pool_row["price_kind"] == "oferta" and pool_row["price_eur"] == 1300
    ws_row = next(r for r in s.api("/api/sim/workspace")["base"] if r["id"] == "P1")
    assert ws_row["price_eur"] == 1300 and ws_row["client"] == "Nowa Spedycja"
    assert next(r for r in s.api("/api/sim/workspace")["base"] if r["id"] == "P2")["price_eur"] == 400        # inne zlecenia bez zmian
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()                              # widać to też w liście z wyszukiwania
    page.wait_for_selector(".offers-grid tbody tr")
    assert poll(lambda: re.search(r"1\D?300", page.locator(".offers-grid tbody tr").filter(has_text="P1").inner_text()) is not None)
    assert "Nowa Spedycja" in page.locator(".offers-grid tbody tr").filter(has_text="P1").inner_text()
