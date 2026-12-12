"""Kalkulator: oferta skopiowana z giełdy (Timocom, Trans.eu) w oknie „Dodaj zlecenie” - aplikacja czyta parametry, użytkownik dopisuje resztę."""
import re

from tests.e2e.conftest import poll
from tests.test_api import CARDS_TEXT


def _fld(page, text):
    """Pole formularza po tekście etykiety (etykiety z podpowiedzią „dopisz” nie pasują do dokładnego get_by_label)."""
    return page.locator("label.field", has_text=text).locator("input").first


def _open(page, s):
    page.goto(s.api_url + "/")
    page.wait_for_selector("tr.row-route")


def test_paste_exchange_offer_fills_the_form_and_user_adds_the_rest(make_stack, page):
    s = make_stack()
    _open(page, s)
    n_before = sum(len(r["children"]) for r in s.fleet())
    page.get_by_role("button", name="Dodaj zlecenie").first.click()
    page.get_by_role("button", name="Wklej z giełdy").click()
    page.get_by_label(re.compile("Oferta skopiowana z giełdy")).fill(CARDS_TEXT)
    page.wait_for_selector("text=Rozpoznano 2 ofert")                                         # dwie karty w jednym tekście: wybór
    page.wait_for_selector("text=Dopisz:")
    assert page.get_by_label("Załadunek: kod pocztowy", exact=True).input_value() == "53021" and page.get_by_label("Rozładunek: kod pocztowy", exact=True).input_value() == "67100"
    assert page.get_by_label("Waga (t)", exact=True).input_value() == "24" and page.get_by_label("LDM", exact=True).input_value() == "13.6"
    assert page.get_by_label("Dystans (km)", exact=True).input_value() == "921" and page.locator("label.field", has_text="Termin płatności").locator("select").input_value() == "60"
    assert page.get_by_label("Data załadunku", exact=True).input_value() == "2026-10-30" and "monitoring" in page.get_by_label("Opis ładunku i pojazdu", exact=True).input_value()
    assert re.search(r"8\d\d", _fld(page, "Fracht (€)").input_value())                  # 3 500 PLN po kursie
    page.get_by_role("radio").nth(1).check()                                                   # druga oferta: bez ceny i zleceniodawcy
    assert page.get_by_label("Załadunek: kod pocztowy", exact=True).input_value() == "57800" and _fld(page, "Fracht (€)").input_value() == ""
    assert "fracht" in page.locator(".alert.ok[role=status]").inner_text() and page.locator(".field.need").count() >= 2        # to trzeba dopisać
    _fld(page, "Zleceniodawca").fill("Moja Spedycja")                                   # użytkownik dopisuje resztę
    _fld(page, "Fracht (€)").fill("1850")
    page.get_by_label("Uwaga", exact=True).fill("Rampa 3")
    page.get_by_role("button", name="Dodaj zlecenie").last.click()
    assert poll(lambda: sum(len(r["children"]) for r in s.fleet()) == n_before + 1, timeout=20)
    from ltl.storage import Store
    plans = [Store(s.db).get_variant(r["variant_id"])["data"] for r in s.fleet()]
    po = next(o for p in plans for o in p["orders"] if o["client"] == "Moja Spedycja")
    assert po["start_postal"] == "57800" and po["price_eur"] == 1850 and po["note"] == "Rampa 3" and po["distance_km"] == 728 and po["pay_term_days"] == 45
    assert po["load_type"] == "LTL" and po["source"] == "Trans.eu" and po["load_from"].startswith("2026-10-30T08:00")


def test_ctrl_v_outside_fields_opens_add_dialog_only_for_a_recognized_offer(make_stack, page):
    s = make_stack()
    _open(page, s)

    def paste(text):
        page.evaluate("""(t) => { const dt = new DataTransfer(); dt.setData('text', t);
            document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""", text)
    paste("to jest zwykły tekst skopiowany z jakiejś strony internetowej, bez żadnej oferty")
    page.wait_for_timeout(800)
    assert page.get_by_role("dialog").count() == 0 and page.locator(".modal").count() == 0                # inny tekst jest ignorowany
    paste(CARDS_TEXT)
    page.wait_for_selector(".modal")
    assert page.get_by_role("button", name="Wklej z giełdy").evaluate("e => e.classList.contains('on')")
    page.wait_for_selector("text=Rozpoznano 2 ofert")
    assert page.get_by_label("Załadunek: kod pocztowy", exact=True).input_value() == "53021"
    page.keyboard.press("Escape")                                                                          # Esc zamyka okno i zapomina wklejony tekst
    page.wait_for_selector(".modal", state="detached")
    page.get_by_role("button", name="Dodaj zlecenie").first.click()
    page.wait_for_selector(".modal")
    assert page.locator(".tabs-mini button.on").inner_text().startswith("Z wyszukiwania")                       # bez starego tekstu: zwykła zakładka startowa
