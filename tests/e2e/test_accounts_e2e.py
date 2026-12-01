"""Konta i wspólne logowanie: zakładanie administratora, logowanie w Streamlicie i w React tym samym ciasteczkiem, wylogowanie."""
from tests.e2e.conftest import poll


def test_setup_admin_login_shared_between_streamlit_and_react(make_stack, browser):
    s = make_stack(streamlit=True, password="serwer-1")
    ctx = browser.new_context(viewport={"width": 1500, "height": 1000})
    p = ctx.new_page()
    p.goto(s.st_url)
    p.get_by_role("link", name="Utwórz konto administratora").wait_for(timeout=60000)
    with p.expect_popup() as pop:
        p.get_by_role("link", name="Utwórz konto administratora").click()
    p = pop.value
    p.wait_for_url("**/login**")
    p.get_by_label("Hasło serwera", exact=False).fill("zle-haslo")
    p.get_by_label("Login", exact=False).fill("andrzej")
    p.get_by_label("Imię i nazwisko", exact=False).fill("Andrzej Oleksy")
    p.get_by_label("Hasło (min", exact=False).fill("haslo1234")
    p.get_by_label("Powtórz hasło").fill("haslo1234")
    p.get_by_role("button", name="Utwórz konto").click()
    p.wait_for_selector("text=Nieprawidłowe hasło serwera")
    p.get_by_label("Hasło serwera", exact=False).fill("serwer-1")
    p.get_by_role("button", name="Utwórz konto").click()
    p.wait_for_url(s.st_url + "/**", timeout=60000)                          # po założeniu konta powrót do Kalkulatora, od razu zalogowany
    p.wait_for_selector("text=Zalogowano: Andrzej Oleksy", timeout=60000)
    r = ctx.new_page()                                                       # to samo ciasteczko w React
    r.goto(s.api_url + "/")
    r.wait_for_selector("text=Andrzej Oleksy")
    r.get_by_title("Konto").click()
    r.get_by_role("button", name="Wyloguj").click()
    r.wait_for_selector("input[placeholder=Login]")
    p.goto(s.st_url)                                                         # wylogowanie w React wylogowuje też Kalkulator
    p.get_by_role("link", name="Zaloguj się").wait_for(timeout=60000)
    with p.expect_popup() as pop:
        p.get_by_role("link", name="Zaloguj się").click()
    q = pop.value
    q.get_by_placeholder("Login").fill("ANDRZEJ")
    q.get_by_placeholder("Hasło").fill("haslo1234")
    q.get_by_role("button", name="Zaloguj").click()
    q.wait_for_url(s.st_url + "/**", timeout=60000)
    ctx.close()


def test_dispatcher_and_personal_plans_follow_the_account(make_stack, browser):
    s = make_stack(password="serwer-1")
    import json, urllib.request
    req = urllib.request.Request(s.api_url + "/api/setup", data=json.dumps({"setup_password": "serwer-1", "username": "ania", "display_name": "Ania Góral", "password": "haslo1234"}).encode(),
                                 headers={"Content-Type": "application/json"})
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    ctx = browser.new_context(viewport={"width": 1650, "height": 1000})
    ctx.add_cookies([{"name": cookie.split("=")[0], "value": cookie.split("=", 1)[1], "url": s.api_url}])
    ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
    page = ctx.new_page()
    page.goto(s.api_url + "/")
    page.wait_for_selector("text=Ania Góral")
    page.get_by_role("button", name="Osobista").click()
    page.get_by_role("button", name="Nowa trasa").click()
    assert poll(lambda: len(s.api("/api/vehicles/1/fleet?scope=personal", headers={"Cookie": cookie})["routes"]) == 1)
    page.get_by_role("button", name="Grupowa").click()
    page.wait_for_function("document.querySelectorAll('tr.row-route').length === 2")      # trasy trybu grupowego (nie osobistego)
    page.get_by_role("button", name="Dodaj zlecenie").first.click()
    page.get_by_role("button", name="Ręcznie").click()
    page.get_by_label("Załadunek: kod pocztowy").fill("20095")
    page.get_by_label("Rozładunek: kod pocztowy").fill("00-001")
    page.get_by_label("LDM").fill("2")
    page.get_by_label("Fracht (€)").fill("500")
    page.get_by_role("button", name="Dodaj zlecenie").last.click()
    kid = poll(lambda: [c for r in s.api("/api/vehicles/1/fleet?scope=group", headers={"Cookie": cookie})["routes"] for c in r["children"] if c["order_id"] == "M1"])
    assert kid and kid[0]["Dyspozytor"] == "Ania Góral"                          # dyspozytor z konta
    ctx.close()
