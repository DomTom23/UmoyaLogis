"""Testy kont użytkowników (ltl.accounts): hasła, sesje, role, blokada prób."""
import pytest

from ltl.accounts import Accounts, AuthError, check_password, hash_password
from ltl.storage import Store


@pytest.fixture
def acc(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    Accounts.reset_locks()
    return Accounts(Store(str(tmp_path / "a.db")))


def test_password_hash_roundtrip():
    h = hash_password("tajne-haslo")
    assert h.startswith("scrypt$") and check_password("tajne-haslo", h) and not check_password("inne", h)
    assert hash_password("tajne-haslo") != h                                         # losowa sól
    assert not check_password("x", "to-nie-jest-hash")


def test_create_user_validation_format_and_login(acc):
    with pytest.raises(AuthError):
        acc.create_user("a b", "Ala", "haslo1234")                                    # spacja w loginie
    with pytest.raises(AuthError):
        acc.create_user("ala", "Ala", "krotkie")                                      # za krótkie hasło
    u = acc.create_user("ala", "Ala Kowalska", "haslo1234")
    assert u["format_name"] == "Ala Kowalska" and "Ala Kowalska" in acc.store.list_formats()
    with pytest.raises(AuthError):
        acc.create_user("ALA", "Inna", "haslo1234")                                   # login unikalny bez względu na wielkość liter
    user, token = acc.login("ALA", "haslo1234")
    assert acc.user_for_token(token)["display_name"] == "Ala Kowalska" and acc.user_for_token("nieznany") is None
    acc.logout(token)
    assert acc.user_for_token(token) is None


def test_last_admin_protected_and_deactivation_ends_sessions(acc):
    admin = acc.create_user("adm", "Adm", "haslo1234", role="admin")
    other = acc.create_user("jan", "Jan", "haslo1234")
    with pytest.raises(AuthError):
        acc.update_user(admin["id"], role="user")
    with pytest.raises(AuthError):
        acc.update_user(admin["id"], active=False)
    _, tok = acc.login("jan", "haslo1234")
    acc.update_user(other["id"], active=False)
    assert acc.user_for_token(tok) is None
    with pytest.raises(AuthError):
        acc.login("jan", "haslo1234")                                                 # konto wyłączone
    acc.update_user(other["id"], active=True, format_name="Format Jana")
    assert acc.get_user(other["id"])["format_name"] == "Format Jana" and "Format Jana" in acc.store.list_formats()


def test_expired_session_and_password_change(acc):
    u = acc.create_user("ola", "Ola", "haslo1234")
    _, tok = acc.login("ola", "haslo1234")
    _, tok2 = acc.login("ola", "haslo1234")
    acc.set_password(u["id"], "noweHaslo99", keep_session=tok)                         # inne sesje wygasają
    assert acc.user_for_token(tok) and acc.user_for_token(tok2) is None
    with acc.store._conn() as c:
        c.execute("UPDATE sessions SET expires_at='2000-01-01T00:00:00'")
    assert acc.user_for_token(tok) is None
    with pytest.raises(AuthError):
        acc.login("ola", "haslo1234")
    assert acc.login("ola", "noweHaslo99")


def test_login_rate_limit(acc):
    acc.create_user("ela", "Ela", "haslo1234")
    for _ in range(5):
        with pytest.raises(AuthError):
            acc.login("ela", "zle", client="1.2.3.4")
    with pytest.raises(AuthError, match="Zbyt wiele"):
        acc.login("ela", "haslo1234", client="1.2.3.4")                               # nawet poprawne hasło - blokada czasowa
    Accounts.reset_locks()
    assert acc.login("ela", "haslo1234")


# ---------------------------------------------------------------- samodzielna rejestracja
def test_register_approval_flow(acc):
    with pytest.raises(AuthError):
        acc.register("jan", "Jan", "haslo1234")                                       # najpierw administrator
    acc.create_user("adm", "Adm", "haslo1234", role="admin")
    assert acc.registration_mode() == "approval"                                       # bez APP_PASSWORD nie ma kodu firmy
    import os
    os.environ["APP_PASSWORD"] = "firma-1"
    try:
        assert acc.registration_mode() == "code"                                        # z APP_PASSWORD domyślnie kod firmy
        acc.set_registration_mode("approval")                                           # wybór administratora wygrywa z domyślnym
        assert acc.registration_mode() == "approval"
    finally:
        del os.environ["APP_PASSWORD"]
    u = acc.register("jan", "Jan Kowalski", "haslo5678")
    assert u["pending"] and not u["active"] and u["role"] == "user" and acc.pending_count() == 1
    assert "Jan Kowalski" in acc.store.list_formats()                                   # własny format ustawień od razu
    with pytest.raises(AuthError, match="zatwierdzenie"):
        acc.login("jan", "haslo5678")                                                     # prawidłowe hasło, konto czeka
    with pytest.raises(AuthError, match="Nieprawidłowy"):
        acc.login("jan", "zle-haslo-1")                                                   # zły login nie zdradza stanu konta
    acc.update_user(u["id"], active=True)                                               # zatwierdzenie
    user, _ = acc.login("jan", "haslo5678")
    assert not user["pending"] and acc.pending_count() == 0
    with pytest.raises(AuthError):
        acc.register("JAN", "Inny", "haslo5678")                                          # login zajęty


def test_register_reject_and_closed(acc):
    acc.create_user("adm", "Adm", "haslo1234", role="admin")
    u = acc.register("jan", "Jan", "haslo5678")
    acc.delete_pending(u["id"])
    assert acc.get_user(u["id"]) is None
    with pytest.raises(AuthError):
        acc.delete_pending(1)                                                              # zatwierdzonych kont nie odrzucamy
    acc.set_registration_mode("closed")
    with pytest.raises(AuthError, match="wyłączone"):
        acc.register("ewa", "Ewa", "haslo5678")
    with pytest.raises(AuthError):
        acc.set_registration_mode("dowolny")


def test_register_with_code_and_pending_cap(acc, monkeypatch):
    from ltl import accounts as A
    acc.create_user("adm", "Adm", "haslo1234", role="admin")
    acc.set_registration_mode("code")
    with pytest.raises(AuthError, match="nie jest ustawiony"):
        acc.register("ewa", "Ewa", "haslo5678", "x")                                      # serwer bez APP_PASSWORD
    monkeypatch.setenv("APP_PASSWORD", "firma-1")
    with pytest.raises(AuthError, match="kod"):
        acc.register("ewa", "Ewa", "haslo5678", "zly", client="1.2.3.4")
    u = acc.register("ewa", "Ewa", "haslo5678", "firma-1", client="1.2.3.4")
    assert u["active"] and not u["pending"] and u["role"] == "user"                      # od razu aktywne
    acc.login("ewa", "haslo5678")
    # limit kont oczekujących
    acc.set_registration_mode("approval")
    monkeypatch.setattr(A, "MAX_PENDING", 2)
    acc.register("a1", "A1", "haslo5678"); acc.register("a2", "A2", "haslo5678")
    with pytest.raises(AuthError, match="Zbyt wiele"):
        acc.register("a3", "A3", "haslo5678")
