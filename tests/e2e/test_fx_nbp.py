"""Kursy walut z NBP w ustawieniach (Symulator i „Koszty…” w Kalkulatorze): przełącznik, stan (tabela, daty), „Pobierz teraz” z atrapą serwera NBP i kursy ręczne."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.e2e.conftest import free_port, poll

TABLE = [{"table": "A", "no": "246/A/NBP/2026", "effectiveDate": "2026-12-18",
          "rates": [{"code": "EUR", "mid": 4.447}, {"code": "CHF", "mid": 4.7825}, {"code": "GBP", "mid": 5.3045}]}]


def fake_nbp():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(TABLE).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    port = free_port()
    srv = HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/"


def test_nbp_rates_switch_status_refresh_and_manual_rates(make_stack, page):
    srv, url = fake_nbp()
    try:
        s = make_stack(env={"LTL_NBP_URL": url})
        page.goto(s.api_url + "/symulator")
        page.wait_for_selector(".sim-settings")
        page.get_by_role("button", name="Koszty i ceny").click()
        auto = page.get_by_label("Kursy walut z NBP")
        assert auto.is_checked()
        assert page.get_by_label("Kurs PLN za 1 EUR").is_disabled() and page.get_by_label("Kurs: EUR za 1 GBP").is_disabled()          # kursy ma NBP
        status = page.get_by_role("status", name="Stan kursów walut")
        status.wait_for()
        assert "zostaną pobrane" in status.inner_text()
        page.get_by_role("button", name="Pobierz teraz").click()
        page.wait_for_selector("text=246/A/NBP/2026")
        assert "4,447" in status.inner_text() and "1,1928" in status.inner_text() and "1,0754" in status.inner_text() and "Ostatnia aktualizacja" in status.inner_text()
        assert poll(lambda: s.api("/api/sim/settings")["values"]["s_pln"] == 4.447, timeout=20)
        assert poll(lambda: page.get_by_label("Kurs PLN za 1 EUR").input_value().replace(",", ".") in ("4.447", "4.4470"), timeout=20)
        # kursy ręczne: wyłączamy automat, pola są aktywne, a wpisany kurs zostaje
        auto.uncheck()
        assert poll(lambda: s.api("/api/sim/settings")["values"]["s_fxauto"] is False, timeout=20)
        pln = page.get_by_label("Kurs PLN za 1 EUR")
        assert pln.is_enabled()
        pln.fill("4.3")
        pln.press("Enter")
        assert poll(lambda: s.api("/api/sim/settings")["values"]["s_pln"] == 4.3, timeout=20)
        assert "wpisane ręcznie" in status.inner_text() and page.get_by_role("button", name="Pobierz teraz").count() == 0
        assert s.api("/api/sim/fx")["from_nbp"] is False
    finally:
        srv.shutdown()
