"""Wpisywanie liczb: przecinek i kropka nie giną (wcześniej „2,5” stawało się 25, a „1500,50” - 150050), błędna wartość nie jest zapisywana."""
from tests.e2e.conftest import poll
from tests.e2e.test_simulator import load_example
from tests.e2e.test_simulator_parity import open_variants


def test_decimals_in_points_and_owned_orders(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/symulator")
    load_example(page)
    open_variants(page)
    page.get_by_text("Start pojazdu i punkty dodatkowe").click()
    page.get_by_role("button", name="Dodaj punkt", exact=True).click()
    page.get_by_role("button", name="Dodaj zlecenie posiadane").click()
    for label in ("LDM punktu 1", "Tony punktu 1", "Cena punktu 1", "LDM posiadanego 1", "Waga posiadanego 1", "Cena posiadanego 1"):
        field = page.get_by_label(label, exact=True)
        for typed, want in (("2,5", "2,5"), ("0.5", "0,5"), ("1500,50" if "Cena" in label else "13,6", "1500,5" if "Cena" in label else "13,6")):
            field.fill("")
            field.press_sequentially(typed)
            assert field.input_value() == typed, label                 # w trakcie pisania tekst zostaje, jak wpisany
            field.blur()
            assert field.input_value() == want, (label, typed)
    price = page.get_by_label("Cena punktu 1", exact=True)
    price.fill("")
    price.press_sequentially("1.500")                                  # tysiąc pięćset czy półtora? - nie zgadujemy
    price.blur()
    assert price.get_attribute("aria-invalid") == "true" and price.input_value() == "1.500"


def test_decimals_in_the_calculator_cells(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    row = page.locator("tr.row-child").first
    row.get_by_role("button", name="1500,00").click()
    cell = row.locator("input.cell-input")
    cell.fill("")
    cell.press_sequentially("1700,50")
    cell.press("Enter")
    assert poll(lambda: s.fleet()[0]["children"][0]["Frachty (€)"] == 1700.5)
    row = page.locator("tr.row-child").first
    row.get_by_role("button", name="1700,50").click()
    cell = row.locator("input.cell-input")
    cell.fill("17oo")                                                  # literówka: nic się nie zapisuje, pole zostaje otwarte i czerwone
    cell.press("Enter")
    assert cell.get_attribute("aria-invalid") == "true"
    cell.press("Escape")
    assert s.fleet()[0]["children"][0]["Frachty (€)"] == 1700.5
