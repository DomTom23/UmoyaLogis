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


def test_self_registration_approval_and_company_code(make_stack, browser):
    import json, urllib.request
    s = make_stack(password="firma-1")
    req = urllib.request.Request(s.api_url + "/api/setup", data=json.dumps({"setup_password": "firma-1", "username": "adm", "display_name": "Admin Główny", "password": "haslo1234"}).encode(),
                                 headers={"Content-Type": "application/json"})
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    assert s.api("/api/settings/registration", headers={"Cookie": cookie})["mode"] == "code"      # domyślnie kod firmy
    put = urllib.request.Request(s.api_url + "/api/settings/registration", data=b'{"mode":"approval"}', method="PUT",
                                 headers={"Content-Type": "application/json", "Cookie": cookie})
    urllib.request.urlopen(put)
    # nowa osoba zakłada konto (tryb z zatwierdzeniem) - w osobnym kontekście, bez ciasteczka
    ctx = browser.new_context(viewport={"width": 1500, "height": 1000})
    p = ctx.new_page()
    p.goto(s.api_url + "/")
    p.get_by_role("button", name="Nie masz konta? Załóż konto").click()
    p.get_by_label("Login", exact=False).fill("jan")
    p.get_by_label("Imię i nazwisko", exact=False).fill("Jan Kowalski")
    p.get_by_label("Hasło (min", exact=False).fill("haslo5678")
    p.get_by_label("Powtórz hasło").fill("inne-haslo")
    p.get_by_role("button", name="Załóż konto").click()
    p.wait_for_selector("text=Hasła się różnią")
    p.get_by_label("Powtórz hasło").fill("haslo5678")
    p.get_by_role("button", name="Załóż konto").click()
    p.wait_for_selector("text=czeka na zatwierdzenie przez administratora")
    p.get_by_placeholder("Login").fill("jan")                              # po założeniu wraca ekran logowania
    p.get_by_placeholder("Hasło").fill("haslo5678")
    p.get_by_role("button", name="Zaloguj").click()
    p.wait_for_selector(".alert.warn:has-text('zatwierdzenie')")
    # administrator zatwierdza w oknie „Konta użytkowników"
    actx = browser.new_context(viewport={"width": 1500, "height": 1000})
    actx.add_cookies([{"name": cookie.split("=")[0], "value": cookie.split("=", 1)[1], "url": s.api_url}])
    a = actx.new_page()
    a.goto(s.api_url + "/")
    a.wait_for_selector("text=Admin Główny")
    a.get_by_title("Konto").click()
    a.get_by_role("button", name="Konta użytkowników").click()
    a.wait_for_selector("text=Oczekują na zatwierdzenie")
    a.get_by_role("button", name="Zatwierdź").click()
    assert poll(lambda: not s.api("/api/users", headers={"Cookie": cookie})[1]["pending"])
    p.get_by_role("button", name="Zaloguj").click()
    p.wait_for_selector("text=Jan Kowalski", timeout=15000)                # zalogowany; imię z konta
    # administrator przełącza na kod firmy: zły kod odrzucony, dobry loguje od razu
    a.get_by_label("Zakładanie kont przez użytkowników").select_option("code")
    assert poll(lambda: s.api("/api/settings/registration", headers={"Cookie": cookie})["mode"] == "code")
    ctx2 = browser.new_context(viewport={"width": 1500, "height": 1000})
    q = ctx2.new_page()
    q.goto(s.api_url + "/")
    q.get_by_role("button", name="Nie masz konta? Załóż konto").click()
    q.get_by_label("Login", exact=False).fill("ewa")
    q.get_by_label("Imię i nazwisko", exact=False).fill("Ewa Nowak")
    q.get_by_label("Hasło (min", exact=False).fill("haslo5678")
    q.get_by_label("Powtórz hasło").fill("haslo5678")
    q.get_by_label("Kod firmy").fill("zly-kod")
    q.get_by_role("button", name="Załóż konto").click()
    q.wait_for_selector("text=Nieprawidłowy kod firmy")
    q.get_by_label("Kod firmy").fill("firma-1")
    q.get_by_role("button", name="Załóż konto").click()
    q.wait_for_selector("text=Ewa Nowak", timeout=15000)
    # tryb wyłączony: link do rejestracji znika
    assert s.api("/api/settings/registration", headers={"Cookie": cookie})["mode"] == "code"
    a.get_by_label("Zakładanie kont przez użytkowników").select_option("closed")
    assert poll(lambda: s.api("/api/settings/registration", headers={"Cookie": cookie})["mode"] == "closed")
    ctx3 = browser.new_context()
    r = ctx3.new_page()
    r.goto(s.api_url + "/")
    r.get_by_placeholder("Login").wait_for()
    assert r.get_by_role("button", name="Nie masz konta? Załóż konto").count() == 0
    for c in (ctx, actx, ctx2, ctx3):
        c.close()
