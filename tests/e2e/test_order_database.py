"""Jedna baza zleceń w przeglądarce: poprawka w tabeli Symulatora (zlecenia, zlecenia w wariancie, historia ofert) zapisuje się po stałym identyfikatorze
zlecenia także w historii ofert i w dzienniku zmian."""
import re

from ltl.storage import Store
from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example


def _uid(s, order_id: str) -> str:
    """Stały identyfikator zlecenia ze stanu roboczego (zapisuje się z krótkim opóźnieniem)."""
    found: list[str] = []
    poll(lambda: found.append(next((r["uid"] for r in s.api("/api/sim/workspace").get("base", []) if r["id"] == order_id and r.get("uid")), "")) or found[-1])
    return found[-1]


def test_table_edits_in_the_simulator_are_saved_in_the_order_database(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    uid = _uid(s, "T3")                                            # zlecenia mają stały identyfikator od wczytania
    st = Store(s.db)
    assert st.history_row_by_uid(uid) is not None                  # i są w historii ofert pod tym samym odciskiem

    # 1) tabela „Zlecenia”: zleceniodawca i cena -> historia + dziennik zmian
    cell = page.get_by_label("Zleceniodawca T3")
    cell.fill("Klient z bazy")
    cell.press("Enter")
    price = page.get_by_label("Cena T3")
    price.fill("1234")
    price.press("Enter")
    assert poll(lambda: (st.history_row_by_uid(uid) or {}).get("client") == "Klient z bazy" and (st.history_row_by_uid(uid) or {}).get("price_eur") == 1234)
    log = s.api(f"/api/orders/{uid}/changes")["changes"]
    assert {(x["field"], x["origin"]) for x in log} >= {("client", "sim"), ("price_eur", "sim")}

    # 2) tabela „Zlecenia w wariancie”: waga i LDM poprawione w komórce trafiają do tej samej bazy
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    page.locator(".ranking tbody tr").first.click()
    page.wait_for_selector(".sim-detail .leaflet-container")
    page.get_by_role("tab", name="Zlecenia w wariancie").click()
    edit = page.locator(".orders-tab tbody tr input[aria-label^='Waga']").first
    oid = edit.get_attribute("aria-label").split()[-1]
    uid2 = _uid(s, oid)
    old = (st.history_row_by_uid(uid2) or {}).get("weight_t")
    edit.fill("1.5")
    edit.press("Enter")
    assert poll(lambda: (st.history_row_by_uid(uid2) or {}).get("weight_t") == 1.5 and old != 1.5)

    # 3) historia ofert: wszystkie pola zlecenia do poprawienia; poprawka idzie do bazy i do dziennika (źródło: historia)
    page.get_by_role("tab", name="1 · Dane").click()
    page.get_by_text("Historia ofert (").click()
    page.wait_for_selector(".sim-hist tbody tr td.nowrap")
    ldm = page.get_by_label(re.compile("^LDM ")).first
    hist_id = int(ldm.get_attribute("aria-label").split()[-1])
    ldm.fill("9.5")
    page.get_by_role("button", name=re.compile("Zapisz zmiany")).click()
    page.wait_for_selector("text=Zapisano zmiany w historii")
    with st._conn() as c:
        hist_uid = c.execute("SELECT fingerprint FROM offer_history WHERE id=?", (hist_id,)).fetchone()[0]
    assert poll(lambda: (st.history_row_by_uid(hist_uid) or {}).get("ldm") == 9.5)
    assert any(x["field"] == "ldm" and x["origin"] == "history" for x in s.api(f"/api/orders/{hist_uid}/changes")["changes"])


def test_last_order_edit_can_be_undone_also_in_the_database_and_ranking_has_arrow_navigation(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    uid = _uid(s, "T3")
    st = Store(s.db)
    before = st.history_row_by_uid(uid)["price_eur"]
    price = page.get_by_label("Cena T3")
    price.fill("4321")
    price.press("Enter")
    assert poll(lambda: st.history_row_by_uid(uid)["price_eur"] == 4321)
    btn = page.get_by_role("button", name=re.compile("Cofnij zmianę T3"))
    btn.wait_for()
    btn.click()                                                                       # przycisk cofa wartość w tabeli i w bazie zleceń
    assert poll(lambda: st.history_row_by_uid(uid)["price_eur"] == before)
    assert poll(lambda: float(page.get_by_label("Cena T3").input_value() or 0) == before)                  # tabela dochodzi do wartości po odpowiedzi serwera (pod obciążeniem nie od razu)
    assert page.get_by_role("button", name=re.compile("Cofnij zmianę")).count() == 0   # stos pusty - przycisk znika
    # Ctrl+Z poza polami tekstowymi działa tak samo
    price = page.get_by_label("Cena T3")
    price.fill("777")
    price.press("Enter")
    assert poll(lambda: st.history_row_by_uid(uid)["price_eur"] == 777)
    page.locator("h1").click()
    page.keyboard.press("Control+z")
    assert poll(lambda: st.history_row_by_uid(uid)["price_eur"] == before)
    # ranking: strzałki przesuwają wybór wariantu
    page.get_by_role("tab", name=re.compile("3 · Warianty")).click()
    page.wait_for_selector(".ranking tbody tr", timeout=60000)
    rows = page.locator(".ranking tbody tr")
    if rows.count() > 1:
        rows.first.click()
        rows.first.focus()
        page.keyboard.press("ArrowDown")
        page.wait_for_function("document.querySelectorAll('.ranking tbody tr')[1].getAttribute('aria-selected') === 'true'")
        page.keyboard.press("ArrowUp")
        page.wait_for_function("document.querySelectorAll('.ranking tbody tr')[0].getAttribute('aria-selected') === 'true'")
