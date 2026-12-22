"""Myto i paliwo wg kraju: edytor stawek w oknie „Koszty…”, przeliczenie trasy i rozbicie na kraje w szufladzie."""
from tests.e2e.conftest import poll


def test_country_rates_are_edited_in_costs_dialog_and_shown_per_country(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    before = s.fleet()[0]
    assert {"DE", "GB"} <= {r["cc"] for r in before["by_country"]}
    page.get_by_role("button", name="Koszty…").click()
    dialog = page.get_by_role("dialog", name="Koszty i czas")
    dialog.get_by_role("button", name="Dodaj typowe kraje").click()
    dialog.get_by_label("Myto w kraju DE").fill("0.40")
    dialog.get_by_label("Paliwo w kraju DE").fill("1.55")
    assert poll(lambda: {"cc": "DE", "toll": 0.4, "fuel": 1.55} in s.api("/api/sim/settings")["values"]["s_countries"])
    assert poll(lambda: s.fleet()[0]["cost"]["tolls"] != before["cost"]["tolls"])                      # trasa przeliczyła się po nowych stawkach
    dialog.get_by_label("Kod kraju").last.fill("X")                                                      # niekompletny wiersz nie psuje zapisu
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    page.get_by_title("Szczegóły trasy").first.click()
    page.get_by_role("heading", name="Koszty wg kraju").wait_for()
    table = page.locator("table.country-costs")
    assert "DE" in table.inner_text() and "GB" in table.inner_text()
    de = next(r for r in s.fleet()[0]["by_country"] if r["cc"] == "DE")
    assert abs(de["toll"] - de["km"] * 0.40) < 0.1
