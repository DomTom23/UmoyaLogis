"""Lista zleceń z wyszukiwania (filtry, dodanie do trasy jednym kliknięciem) i porównanie wariantów trasy."""
import pandas as pd

from tests.e2e.conftest import poll


def seed_pool(s):
    from ltl.storage import Store
    base = dict(client="Klient", start_postal="20095", end_postal="75001", ldm=3.0, weight_t=4.0, start_lat=53.5, start_lon=10.0,
                end_lat=48.8, end_lon=2.3, load_date="2026-12-10", unload_date="2026-12-12")
    rows = [dict(base, id="P1", start_country="DE", end_country="FR", price_eur=900.0, price_used_eur=900.0, distance_est_km=1000),
            dict(base, id="P2", start_country="DE", end_country="FR", price_eur=400.0, price_used_eur=400.0, distance_est_km=1000, ldm=9.0),
            dict(base, id="P3", start_country="PL", start_postal="00-001", end_country="DE", end_postal="10115", price_eur=1200.0,
                 price_used_eur=1200.0, distance_est_km=600)]
    Store(s.db).save_pool("Domyślny", pd.DataFrame(rows))


def test_offers_tab_filters_and_one_click_add(make_stack, page):
    s = make_stack()
    seed_pool(s)
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_role("button", name="Zlecenia z wyszukiwania").click()
    page.wait_for_selector(".offers-grid tbody tr")
    assert page.locator(".offers-grid tbody tr").count() == 3
    first = page.locator(".offers-grid tbody tr").first.locator("td").nth(2).inner_text()
    assert first == "P3"                                                   # domyślnie najwyższe €/km (2,0 vs 0,9 vs 0,4)
    page.get_by_label("LDM do").fill("5")                                  # filtr: P2 (9 LDM) znika
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr').length === 2")
    page.get_by_label("Rozładunek").select_option("FR")
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr').length === 1")
    assert page.locator(".offers-grid tbody tr").first.locator("td").nth(2).inner_text() == "P1"
    page.get_by_role("button", name="Wyczyść filtry").click()
    # jedno kliknięcie: dodaje do wybranej (ostatniej) trasy - bez okna dialogowego
    n_before = len(s.fleet()[-1]["children"])
    page.locator(".offers-grid tbody tr").filter(has_text="P1").get_by_role("button", name="Dodaj").click()
    assert poll(lambda: len(s.fleet()[-1]["children"]) == n_before + 1)
    page.wait_for_selector(".offers-grid tr.used:has-text('P1')")          # oznaczone jako już na trasie
    page.get_by_label("ukryj dodane do tras").check()
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr').length === 2")
    # cel „Nowa trasa": kliknięcie tworzy trasę, a kolejne zlecenia wpadają już do niej
    n_routes = len(s.fleet())
    page.locator(".offers-bar select").select_option("new")
    page.locator(".offers-grid tbody tr").filter(has_text="P3").get_by_role("button", name="Dodaj").click()
    assert poll(lambda: len(s.fleet()) == n_routes + 1)
    page.wait_for_function("document.querySelectorAll('.offers-grid tbody tr').length === 1")
    page.locator(".offers-grid tbody tr").first.get_by_role("button", name="Dodaj").click()
    assert poll(lambda: len(s.fleet()[-1]["children"]) == 2) and len(s.fleet()) == n_routes + 1


def test_compare_variants_dialog(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    first = s.fleet()[0]
    import json, urllib.request
    req = urllib.request.Request(f"{s.api_url}/api/routes/{first['route_id']}/variants?scope=group", method="POST",
                                 data=json.dumps({"copy_from": first["variant_id"]}).encode(), headers={"Content-Type": "application/json"})
    new_variant = json.load(urllib.request.urlopen(req))["variant_id"]
    req = urllib.request.Request(f"{s.api_url}/api/variants/{new_variant}/orders/T2?version=1&scope=group", method="DELETE")
    urllib.request.urlopen(req)                                             # wariant 2: bez zlecenia T2 (inny zysk i km)
    page.reload()
    page.wait_for_selector("tr.row-route")
    page.locator("tr.row-route").first.get_by_title("Szczegóły trasy").click()
    page.get_by_role("button", name="Porównanie wariantów").click()
    page.wait_for_selector(".cmp-table")
    assert page.locator(".cmp-card").count() == 2
    assert page.locator(".cmp-table thead th").count() == 3                 # etykieta + dwa warianty
    assert page.locator(".cmp-table td.best").count() > 0
    assert page.locator(".chart").count() >= 4
    assert page.get_by_text("Najwyższy zysk").count() >= 1
    page.get_by_role("button", name="Wybierz wariant").last.click()           # ⭐ przechodzi na wariant 2 i okno się zamyka
    page.wait_for_selector(".cmp-table", state="detached")
    assert poll(lambda: s.fleet()[0]["active_variant_id"] == new_variant)


def test_edit_route_start_point_and_departure(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    page.get_by_title("Szczegóły trasy").first.click()
    page.get_by_role("button", name="Przebieg trasy").click()
    page.wait_for_selector(".start-box:has-text('62-800')")                # domyślnie start pojazdu
    box = page.locator(".start-box")
    box.get_by_role("button", name="Zmień start i wyjazd").click()               # formularz jest domyślnie zwinięty (zwarta linia startu)
    box.get_by_label("Kraj").fill("DE")
    box.get_by_label("Kod pocztowy").fill("10115")
    box.get_by_label("Miejscowość").fill("Berlin")
    box.get_by_label("Wyjazd z punktu startowego").fill("2026-12-03T06:00")
    box.get_by_role("button", name="Zapisz punkt startowy").click()
    assert poll(lambda: s.fleet()[0]["row"]["Start/Załadunek"] == "03.12.2026" and "Berlin" in s.fleet()[0]["row"]["Skąd"])
    page.wait_for_selector(".start-box:has-text('własny punkt startowy')")
    box.get_by_role("button", name="Wróć do startu automatycznego").click()
    assert poll(lambda: "Kalisz" in s.fleet()[0]["row"]["Skąd"] or "62-800" in s.fleet()[0]["row"]["Skąd"])


def test_second_route_starts_from_previous_end_and_can_start_from_base(make_stack, page):
    """Druga trasa auta startuje z końca pierwszej (tak jest liczona); przycisk „Start z bazy auta” wymusza bazę i da się go cofnąć."""
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    first, second = s.fleet()[0], s.fleet()[1]
    assert second["row"]["Skąd"] == first["row"]["Dokąd"]                    # „Skąd” = koniec poprzedniej trasy, a koszty liczą się od tego samego miejsca
    km_chain = second["row"]["Km"]
    page.locator("tr.row-route").nth(1).get_by_title("Szczegóły trasy").click()                        # druga trasa auta
    page.get_by_role("button", name="Przebieg trasy").click()
    page.wait_for_selector(".start-box:has-text('z końca poprzedniej trasy auta')")
    page.locator(".start-box").get_by_role("button", name="Start z bazy auta").click()
    assert poll(lambda: "Kalisz" in s.fleet()[1]["row"]["Skąd"] or "62-800" in s.fleet()[1]["row"]["Skąd"])
    assert s.fleet()[1]["row"]["Km"] > km_chain + 500                          # dojazd z Kalisza do Bristolu wrócił do kosztów
    page.wait_for_selector(".start-box:has-text('ze startu pojazdu')")
    page.locator(".start-box").get_by_role("button", name="Start z końca poprzedniej trasy").click()
    assert poll(lambda: s.fleet()[1]["row"]["Km"] == km_chain and s.fleet()[1]["row"]["Skąd"] == first["row"]["Dokąd"])
    page.wait_for_selector(".start-box:has-text('z końca poprzedniej trasy auta')")
