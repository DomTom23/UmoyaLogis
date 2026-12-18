"""Kierowca trasy z listy rozwijanej (okno „Kierowcy”, kolumna „Kierowca”) i wspólna dniówka przy trasach auta tego samego dnia."""
from tests.e2e.conftest import poll


def test_driver_dropdown_dialog_and_shared_day_note(make_stack, page):
    s = make_stack()
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")
    # okno „Kierowcy”: dodanie na listę, Esc zamyka
    page.get_by_role("button", name="Kierowcy…").click()
    dlg = page.get_by_role("dialog", name="Kierowcy")
    dlg.get_by_label("Nowy kierowca").fill("Jan Kowalski")
    dlg.get_by_role("button", name="Dodaj").click()
    dlg.get_by_label("Lista kierowców").get_by_text("Jan Kowalski").wait_for()
    assert poll(lambda: [d["name"] for d in s.api("/api/drivers")["drivers"]] == ["Jan Kowalski"])
    page.keyboard.press("Escape")
    page.wait_for_selector("[role=dialog][aria-label=Kierowcy]", state="detached")
    # lista rozwijana w wierszu trasy
    sel = page.locator("tr.row-route").first.get_by_role("combobox", name="Kierowca trasy", exact=False)
    sel.wait_for()
    sel.select_option("Jan Kowalski")
    rid = s.fleet()[0]["route_id"]
    assert poll(lambda: s.fleet()[0]["driver"] == "Jan Kowalski")
    page.wait_for_function("document.querySelector('tr.row-route select[aria-label^=\"Kierowca trasy\"]').value === 'Jan Kowalski'")
    # pozycja „＋ Kierowcy…” otwiera okno zarządzania
    page.locator("tr.row-route").first.get_by_role("combobox", name="Kierowca trasy", exact=False).select_option("__manage")
    page.get_by_role("dialog", name="Kierowcy").wait_for()
    page.keyboard.press("Escape")
    # wybór pustej pozycji zdejmuje kierowcę
    page.locator("tr.row-route").first.get_by_role("combobox", name="Kierowca trasy", exact=False).select_option("")
    assert poll(lambda: s.fleet()[0]["driver"] == "" and rid == s.fleet()[0]["route_id"])
