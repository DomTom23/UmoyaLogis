"""Infrastruktura testów przeglądarkowych: uruchamia atrapę Valhalli, API (uvicorn) i - gdy potrzeba - Streamlit na wolnych
portach z tymczasową bazą, a potem je zatrzymuje. Wymaga: playwright z Chromium oraz zbudowanego frontendu (web/dist).

Uruchomienie:  cd web && npm ci && npm run build && cd ..
               python -m pytest -m e2e tests/e2e -q
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/e2e" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.e2e)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float = 90.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"Serwer nie odpowiada: {url}")


def poll(fn, timeout: float = 12.0, every: float = 0.3):
    """Czeka, aż ``fn()`` zwróci prawdę (np. zmiana zapisana w bazie po akcji w przeglądarce); zwraca ostatnią wartość."""
    end = time.time() + timeout
    val = fn()
    while not val and time.time() < end:
        time.sleep(every)
        try:
            val = fn()
        except Exception:
            val = None
    return val


class Stack:
    def __init__(self, tmp: Path, streamlit: bool, password: str | None, landing: bool = False, env: dict | None = None):
        import fake_valhalla
        self.tmp, self.password = tmp, password
        self.db = str(tmp / "t.db")
        self.api_port = free_port()
        self.st_port = free_port() if streamlit else None
        self.fake, fake_url = fake_valhalla.start()
        self.env = {**os.environ, "HOME": str(tmp), "LTL_DB_PATH": self.db, "LTL_GEOCACHE_PATH": str(tmp / "geo.json"),
                    "VALHALLA_URL": fake_url, "PYTHONPATH": str(ROOT), "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false"}
        self.env.pop("APP_PASSWORD", None)
        self.env["LTL_NBP"] = "0"                                              # testy nie odpytują NBP (kursy z atrapą: ``env={"LTL_NBP_URL": ...}`` i ręczne „Pobierz teraz”)
        self.env.update(env or {})
        self.env["LTL_STREAMLIT_LANDING"] = "1" if landing else "0"          # testy Streamlita zaczynają od starego Symulatora (bez tablicy z przejściem do nowego)
        if password:
            self.env["APP_PASSWORD"] = password
        self.api_url = f"http://localhost:{self.api_port}"
        self.st_url = f"http://localhost:{self.st_port}" if streamlit else None
        self.env["WORKSPACE_URL"] = self.api_url
        if self.st_url:
            self.env["CALCULATOR_URL"] = self.st_url
        self.procs: list[subprocess.Popen] = []

    def seed(self) -> None:
        """Dwa auta (WX 111, WX 222) i - do list - dwie trasy auta WX 111 z trzema zleceniami."""
        os.environ["LTL_DB_PATH"] = self.db
        from ltl import workspace as w
        from ltl.storage import Store
        st = Store(self.db)
        v1 = st.save_vehicle(name="WX 111", body="firanka", start_country="PL", start_postal="62-800", start_city="Kalisz")
        st.save_vehicle(name="WX 222", start_country="DE", start_postal="10115", start_city="Berlin")

        def plan(rows):
            p = w.new_plan()
            for r in rows:
                p["orders"].append(w.clean_order(r))
                p["stops"] += [{"kind": "L", "order_id": r["id"]}, {"kind": "U", "order_id": r["id"]}]
            return p

        def o(i, client, sc, sp, sct, ec, ep, ect, price, ldm, wt, km, ld, ud, slat, slon, elat, elon, disp, pay="nieopłacone", term=30):
            return dict(id=i, client=client, start_country=sc, start_postal=sp, start_city=sct, end_country=ec, end_postal=ep,
                        end_city=ect, price_eur=price, ldm=ldm, weight_t=wt, distance_km=km, load_date=ld, unload_date=ud,
                        start_lat=slat, start_lon=slon, end_lat=elat, end_lon=elon, dispatcher=disp, pay_status=pay, pay_term_days=term)
        st.create_route("group", "", v1, plan([
            o("T1", "SPEDIVO SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ", "DE", "22113", "Hamburg", "GB", "BS43 3FG", "Bristol", 1500, 6, 10, 1100,
              "2026-11-26", "2026-12-01", 53.5, 10.0, 51.4, -2.7, "Andrzej Oleksy"),
            o("T2", "Leonh. H. Knubben Speditions GmbH", "DE", "38304", "Wolfenbüttel", "GB", "WR14 1JJ", "Malvern", 1000, 5, 8, 1250,
              "2026-11-26", "2026-12-01", 52.1, 10.5, 52.1, -2.3, "Anna Góral", "opłacone", 15)]), by="Andrzej Oleksy")
        st.create_route("group", "", v1, plan([
            o("T3", "GOODFERRY TRANSPORT", "GB", "BS43 3FG", "Bristol", "DE", "59192", "Bergkamen", 2100, 8, 14, 1300,
              "2026-12-03", "2026-12-05", 51.4, -2.7, 51.6, 7.6, "Anna Góral")]), by="Anna Góral")

    def start(self) -> "Stack":
        self.procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "api.app:app", "--port", str(self.api_port), "--log-level", "warning"],
                                           cwd=ROOT, env=self.env))
        if self.st_port:
            self.procs.append(subprocess.Popen([sys.executable, "-m", "streamlit", "run", "app.py", "--server.port", str(self.st_port),
                                                "--server.headless", "true"], cwd=ROOT, env=self.env,
                                               stdout=open(self.tmp / "streamlit.log", "w"), stderr=subprocess.STDOUT))
        wait_http(f"{self.api_url}/api/session")
        if self.st_url:
            wait_http(f"{self.st_url}/_stcore/health")
        return self

    def stop(self) -> None:
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        self.fake.shutdown()

    def api(self, path: str, headers: dict | None = None):
        req = urllib.request.Request(self.api_url + path, headers=headers or {})
        return json.load(urllib.request.urlopen(req, timeout=30))

    def fleet(self, vid: int = 1, scope: str = "group") -> list[dict]:
        return self.api(f"/api/vehicles/{vid}/fleet?scope={scope}")["routes"]


def _need_dist() -> None:
    if not (ROOT / "web" / "dist" / "index.html").exists():
        pytest.skip("brak zbudowanego frontendu: cd web && npm ci && npm run build")


@pytest.fixture(scope="session")
def pw():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    exe = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    try:
        b = pw.chromium.launch(args=["--no-sandbox"], **({"executable_path": exe} if exe else {}))
    except Exception as e:                                   # brak zainstalowanej przeglądarki: python -m playwright install chromium
        pytest.skip(f"Chromium niedostępny: {e}")
    yield b
    b.close()


@pytest.fixture
def make_stack(tmp_path):
    """Fabryka: ``make_stack(streamlit=False, password=None, seed=True, landing=False)`` -> uruchomiony Stack (zatrzymywany po teście)."""
    created: list[Stack] = []

    def make(streamlit: bool = False, password: str | None = None, seed: bool = True, landing: bool = False, env: dict | None = None) -> Stack:
        _need_dist()
        s = Stack(tmp_path, streamlit, password, landing, env)
        if seed:
            s.seed()
        created.append(s.start())
        return s
    yield make
    for s in created:
        s.stop()
    if os.environ.get("E2E_KEEP_LOGS"):                      # E2E_KEEP_LOGS=1: pokaż log Streamlita po teście (diagnostyka)
        log = tmp_path / "streamlit.log"
        if log.exists():
            print(log.read_text()[-4000:])


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1650, "height": 1000})
    ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")      # WX 111 (pierwsze auto z danymi)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.js_errors = errors
    yield pg
    ctx.close()
    assert not errors, f"Błędy JavaScript w przeglądarce: {errors}"
