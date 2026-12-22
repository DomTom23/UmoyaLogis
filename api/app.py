"""API Kalkulatora (FastAPI) dla frontendu React. Uruchomienie: ``uvicorn api.app:app --port 8502``.

Dane i obliczenia pochodzą z modułów ``ltl`` (ta sama baza SQLite co Symulator). Logowanie: konta użytkowników (``ltl.accounts``),
sesja w ciasteczku ``ltl_session`` wspólnym z Symulatorem. Bez kont i bez APP_PASSWORD aplikacja działa otwarcie, a tożsamość
(tryb osobisty) to imię z nagłówka ``X-User``."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.responses import Response as RawResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ltl import archive as arch
from ltl import nbp
from ltl import parsers
from ltl import cargo
from ltl import quality
from ltl import validate
from ltl import workspace as ws
from ltl.export import fleet_to_xlsx
from ltl.accounts import COOKIE, SESSION_DAYS, Accounts, AuthError, owner_of
from ltl.storage import InvalidName, Locked, NameExists, PlanConflict, StatusConflict, Store
from ltl.ws_service import NeedsForce, WorkspaceService, jsonable
from api.fastjson import fast_json
from api.sim import make_router as make_sim_router

@asynccontextmanager
async def _lifespan(_app):
    """Wątek tła: kursy walut z NBP co 12 godzin (``ltl/nbp.py``; ``LTL_NBP=0`` wyłącza)."""
    updater = nbp.start_updater(lambda: service().store)
    yield
    if updater is not None:
        updater.stop()


app = FastAPI(title="Symulator tras LTL - Kalkulator API", lifespan=_lifespan)
@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Podstawowe nagłówki bezpieczeństwa: bez zgadywania typu pliku, bez osadzania aplikacji w cudzych ramkach (clickjacking)."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    # UWAGA: nie „same-origin” ani „no-referrer” - kafelki map z OpenStreetMap wymagają nagłówka Referer (polityka użycia) i bez niego
    # odpowiadają „403 Access blocked”. Ta wartość wysyła do innych serwerów tylko adres strony (origin), bez ścieżki i parametrów.
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.add_middleware(GZipMiddleware, minimum_size=1024)      # JSON tras i pliki JS/CSS idą skompresowane (kilka razy mniej danych)
_service: WorkspaceService | None = None


def service() -> WorkspaceService:
    global _service
    if _service is None:
        _service = WorkspaceService(Store(), os.environ.get("VALHALLA_URL"))
    return _service


def reset_service(store: Store | None = None) -> WorkspaceService:
    """Do testów: podmienia usługę (np. na bazę tymczasową)."""
    global _service
    _service = WorkspaceService(store or Store(), os.environ.get("VALHALLA_URL"))
    return _service


# ------------------------------------------------------------------ konta i sesja
def accounts() -> Accounts:
    return Accounts(service().store)


def _token_of(request: Request) -> str | None:
    return request.cookies.get(COOKIE)


def auth(request: Request) -> dict | None:
    """Zalogowane konto; None w trybie otwartym (brak kont i APP_PASSWORD). Inaczej 401 (kod ``login`` albo ``setup``)."""
    acc = accounts()
    mode = acc.mode()
    if mode == "open":
        return None
    user = acc.user_for_token(_token_of(request)) if mode == "login" else None
    if user is None:
        raise HTTPException(401, {"code": mode if mode == "setup" else "login", "message": "Wymagane logowanie"})
    return user


app.include_router(make_sim_router(auth, lambda: service().store))


def admin(user: dict | None = Depends(auth)) -> dict | None:
    if user is not None and user["role"] != "admin":
        raise HTTPException(403, "Tylko administrator")
    return user


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * SESSION_DAYS, path="/")


class LoginBody(BaseModel):
    username: str
    password: str


class SetupBody(BaseModel):
    setup_password: str = ""
    username: str
    display_name: str
    password: str


@app.get("/api/session")
def session(request: Request):
    acc = accounts()
    mode = acc.mode()
    user = acc.user_for_token(_token_of(request)) if mode == "login" else None
    out = {"mode": mode, "authenticated": mode == "open" or user is not None, "user": user}
    if mode == "login":
        out["registration"] = acc.registration_mode()                    # approval | code | closed (ekran logowania pokazuje formularz)
        if user is not None and user["role"] == "admin":
            out["pending_count"] = acc.pending_count()
    return out


@app.post("/api/login")
def login(body: LoginBody, request: Request, response: Response):
    try:
        user, token = accounts().login(body.username, body.password, request.client.host if request.client else "")
    except AuthError as e:
        raise HTTPException(401, {"code": "bad_login", "message": str(e)})
    _set_cookie(response, token)
    return {"ok": True, "user": user}


@app.post("/api/setup")
def setup(body: SetupBody, request: Request, response: Response):
    acc = accounts()
    try:
        acc.setup_first_admin(body.setup_password, body.username, body.display_name, body.password)
        user, token = acc.login(body.username, body.password, request.client.host if request.client else "")
    except AuthError as e:
        raise HTTPException(400, {"code": "setup", "message": str(e)})
    _set_cookie(response, token)
    return {"ok": True, "user": user}


class RegisterBody(BaseModel):
    username: str
    display_name: str
    password: str
    code: str = ""


@app.post("/api/register")
def register(body: RegisterBody, request: Request, response: Response):
    """Samodzielne założenie konta. Tryb ``code``: konto działa od razu (logujemy); ``approval``: czeka na administratora."""
    acc = accounts()
    client = request.client.host if request.client else ""
    try:
        user = acc.register(body.username, body.display_name, body.password, body.code, client)
        if user["pending"]:
            return {"ok": True, "pending": True, "user": None}
        user, token = acc.login(body.username, body.password, client)
    except AuthError as e:
        raise HTTPException(400, {"code": "register", "message": str(e)})
    _set_cookie(response, token)
    return {"ok": True, "pending": False, "user": user}


class RegistrationBody(BaseModel):
    mode: str


@app.get("/api/settings/registration")
def get_registration(_: dict | None = Depends(admin)):
    acc = accounts()
    return {"mode": acc.registration_mode(), "code_set": bool(os.environ.get("APP_PASSWORD")), "pending_count": acc.pending_count()}


@app.put("/api/settings/registration")
def set_registration(body: RegistrationBody, _: dict | None = Depends(admin)):
    try:
        accounts().set_registration_mode(body.mode)
    except AuthError as e:
        raise HTTPException(400, {"code": "registration", "message": str(e)})
    return {"mode": body.mode}


@app.delete("/api/users/{user_id}/pending")
def reject_pending(user_id: int, _: dict | None = Depends(admin)):
    try:
        accounts().delete_pending(user_id)
    except AuthError as e:
        raise HTTPException(400, {"code": "user", "message": str(e)})
    return {"ok": True}


def _safe_next(request: Request, nxt: str) -> str:
    """Adres powrotu po wylogowaniu/logowaniu: tylko ta sama nazwa hosta (np. Symulator na innym porcie) albo ścieżka względna."""
    if not nxt:
        return "/"
    u = urlparse(nxt)
    if not u.scheme and not u.netloc and nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    return nxt if u.scheme in ("http", "https") and u.hostname == host else "/"


@app.get("/api/logout")
def logout_redirect(request: Request, next: str = ""):
    accounts().logout(_token_of(request))
    r = RedirectResponse(_safe_next(request, next), status_code=303)
    r.delete_cookie(COOKIE, path="/")
    return r


@app.post("/api/logout")
def logout(request: Request, response: Response):
    accounts().logout(_token_of(request))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class PasswordBody(BaseModel):
    old_password: str
    new_password: str


@app.post("/api/me/password")
def change_password(body: PasswordBody, request: Request, user: dict | None = Depends(auth)):
    if user is None:
        raise HTTPException(400, "Konta nie są włączone")
    acc = accounts()
    try:
        acc.login(user["username"], body.old_password)                 # sprawdza stare hasło (z blokadą prób)
        acc.set_password(user["id"], body.new_password, keep_session=_token_of(request))
    except AuthError as e:
        raise HTTPException(400, {"code": "password", "message": str(e)})
    return {"ok": True}


class UserBody(BaseModel):
    username: str
    display_name: str
    password: str
    role: str = "user"
    format_name: str | None = None


class UserPatch(BaseModel):
    display_name: str | None = None
    role: str | None = None
    active: bool | None = None
    format_name: str | None = None
    password: str | None = None


@app.get("/api/users")
def list_users(_: dict | None = Depends(admin)):
    return accounts().list_users()


@app.post("/api/users")
def create_user(body: UserBody, _: dict | None = Depends(admin)):
    try:
        return accounts().create_user(body.username, body.display_name, body.password, body.role, body.format_name)
    except AuthError as e:
        raise HTTPException(400, {"code": "user", "message": str(e)})


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserPatch, _: dict | None = Depends(admin)):
    acc = accounts()
    try:
        u = acc.update_user(user_id, body.display_name, body.role, body.active, body.format_name)
        if body.password:
            acc.set_password(user_id, body.password)
        return u
    except AuthError as e:
        raise HTTPException(400, {"code": "user", "message": str(e)})


# ------------------------------------------------------------------ błędy
@app.exception_handler(PlanConflict)
async def _conflict(_: Request, e: PlanConflict):
    cur = e.current or {}
    return JSONResponse(status_code=409, content=jsonable({
        "code": "conflict" if e.current else "gone",
        "message": ("Wariant został w międzyczasie zmieniony" + (f" ({cur.get('updated_by') if cur.get('updated_by') not in (None, '', '—') else 'inna osoba'})" if cur else "")
                    if e.current else "Ten wariant został usunięty"),
        "current": {"version": cur.get("version"), "updated_by": cur.get("updated_by"), "updated_at": cur.get("updated_at")} if cur else None}))


@app.exception_handler(Locked)
async def _locked(_: Request, e: Locked):
    return JSONResponse(status_code=409, content={"code": "locked", "message": str(e)})


@app.exception_handler(StatusConflict)
async def _status_conflict(_: Request, e: StatusConflict):
    msg = ("Tej trasy już nie ma (ktoś ją usunął)." if e.current is None
           else f"Status trasy zmienił się w międzyczasie (teraz: {WorkspaceService.status_name(e.current)}). Odświeżono listę.")
    return JSONResponse(status_code=409, content={"code": "status", "message": msg, "current": e.current})


@app.exception_handler(NeedsForce)
async def _needs_force(_: Request, e: NeedsForce):
    return JSONResponse(status_code=409, content={"code": "routing", "message": str(e)})


@app.exception_handler(ValueError)
async def _value_error(_: Request, e: ValueError):
    return JSONResponse(status_code=400, content={"code": "invalid", "message": str(e)})


@app.exception_handler(NameExists)
async def _name_exists(_: Request, e: NameExists):
    return JSONResponse(status_code=409, content={"code": "name_exists", "message": str(e)})


@app.exception_handler(InvalidName)
async def _invalid_name(_: Request, e: InvalidName):
    return JSONResponse(status_code=422, content={"code": "invalid_name", "message": str(e)})


# ------------------------------------------------------------------ tożsamość i zakres danych
class Scope:
    """Zakres danych i tożsamość: zalogowane konto (nazwa = dyspozytor/podpis, login = właściciel planów osobistych) albo - w trybie
    otwartym - imię z nagłówka ``X-User`` (frontend koduje je, bo nagłówki HTTP to tylko ASCII)."""

    def __init__(self, request: Request, scope: str = "group", x_user: str = Header(default="")):
        if scope not in ("group", "personal"):
            raise HTTPException(422, "scope: group albo personal")
        self.account = auth(request)
        self.user, key = owner_of(self.account, unquote(x_user))
        if scope == "personal" and not self.user:
            raise HTTPException(400, "Tryb osobisty wymaga imienia")
        self.scope = scope
        self.owner = key if scope == "personal" else ""
        self.key = key


def _my_key(request: Request, x_user: str = "") -> str:
    """Klucz właściciela planów osobistych bieżącego użytkownika (do sprawdzania dostępu do cudzych tras)."""
    return owner_of(auth(request), unquote(x_user))[1]


def _allow(scope: str, owner: str, request: Request) -> None:
    """Plan osobisty widzi i zmienia tylko jego właściciel; grupowy - każdy zalogowany."""
    if scope == "personal" and owner != _my_key(request, request.headers.get("x-user", "")):
        raise HTTPException(403, "To jest plan osobisty innego użytkownika")


def _route_scope(route_id: int) -> tuple[str, str]:
    with service().store._conn() as c:
        row = c.execute("SELECT scope, owner FROM routes WHERE id=?", (int(route_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Nie ma takiej trasy")
    return row[0], row[1]


def _guard_route(route_id: int, request: Request) -> None:
    _allow(*_route_scope(route_id), request)


def _guard_variant(variant_id: int, request: Request) -> None:
    row = service().store.get_variant(variant_id)
    if row is None:
        raise HTTPException(404, "Nie ma takiego wariantu")
    _guard_route(row["route_id"], request)


def _vehicle(vid: int) -> dict:
    v = service().vehicle(vid)
    if v is None:
        raise HTTPException(404, "Nie ma takiego pojazdu")
    return v


# ------------------------------------------------------------------ pulpit
@app.get("/api/dashboard")
def dashboard(scope: Scope = Depends()):
    """Ekran startowy: trasy w trakcie, należności i stan aut (``Scope`` sprawdza logowanie i tryb grupowy / osobisty)."""
    return service().dashboard(scope.scope, scope.owner)


# ------------------------------------------------------------------ konfiguracja, pojazdy
@app.get("/api/config", dependencies=[Depends(auth)])
def config(fmt: str | None = None, user: dict | None = Depends(auth)):
    svc = service()
    c = svc.ctx(fmt or (user["format_name"] if user else None))
    return {"formats": svc.formats(), "format": c.fmt, "pay_statuses": list(ws.PAY_STATUSES), "pay_terms": list(ws.PAY_TERMS),
            "drivers": [d["name"] for d in svc.store.list_drivers()],
            "paid_kinds": ["Prom", "Pociąg", "Tunel", "Inny"],
            "user": user,
            "settings": {"fuel_price_eur": c.cost.fuel_price_eur, "fuel_l_per_100km": c.cost.fuel_l_per_100km,
                         "day_cost_eur": c.cost.day_cost_eur, "toll_eur_per_km": c.cost.toll_eur_per_km,
                         "avg_speed_kmh": c.cost.avg_speed_kmh, "provider": c.rcfg.provider}}


@app.get("/api/vehicles", dependencies=[Depends(auth)])
def vehicles(scope: Scope = Depends()):
    svc = service()
    overview = svc.store.routes_overview(scope.scope, scope.owner)
    return [{**v, **overview.get(v["id"], {"n_routes": 0, "n_done": 0, "n_orders": 0})} for v in svc.vehicles()]


class VehicleBody(BaseModel):
    name: str
    note: str = ""
    body: str = ""
    max_ldm: float = 15.6
    max_weight_t: float = 26.0
    start_country: str = ""
    start_postal: str = ""
    start_city: str = ""


@app.post("/api/vehicles", dependencies=[Depends(auth)])
def create_vehicle(b: VehicleBody):
    return {"id": service().store.save_vehicle(None, **validate.vehicle(b.model_dump()))}


@app.put("/api/vehicles/{vid}", dependencies=[Depends(auth)])
def update_vehicle(vid: int, b: VehicleBody):
    _vehicle(vid)
    service().store.save_vehicle(vid, **validate.vehicle(b.model_dump()))
    return {"id": vid}


@app.delete("/api/vehicles/{vid}", dependencies=[Depends(auth)])
def retire_vehicle(vid: int):
    _vehicle(vid)
    service().store.retire_vehicle(vid)
    return {"ok": True}


# ------------------------------------------------------------------ trasy auta (lista: trasy z zleceniami)
@app.get("/api/vehicles/{vid}/fleet", dependencies=[Depends(auth)])
def fleet(vid: int, fmt: str | None = None, selected: str = "", scope: Scope = Depends()):
    """Trasy auta po kolei. ``selected`` = ``trasa:wariant,trasa:wariant`` (domyślnie wariant aktywny)."""
    svc = service()
    sel = {}
    for part in filter(None, selected.split(",")):
        try:
            r, v = part.split(":")
            sel[int(r)] = int(v)
        except ValueError:
            raise HTTPException(422, "selected: trasa:wariant,...")
    return fast_json({"routes": svc.fleet(svc.ctx(fmt), _vehicle(vid), scope.scope, scope.owner, sel)})


@app.get("/api/vehicles/{vid}/export.xlsx", dependencies=[Depends(auth)])
def export_fleet(vid: int, fmt: str | None = None, selected: str = "", scope: Scope = Depends()):
    """Excel z trasami auta (wiersz trasy + jej zlecenia, jak w arkuszu), podsumowaniem i płatnymi odcinkami."""
    from datetime import date as _date
    from urllib.parse import quote
    svc = service()
    sel = {}
    for part in filter(None, selected.split(",")):
        try:
            r, v = part.split(":")
            sel[int(r)] = int(v)
        except ValueError:
            raise HTTPException(422, "selected: trasa:wariant,...")
    vehicle = _vehicle(vid)
    ctx = svc.ctx(fmt)
    routes = svc.fleet(ctx, vehicle, scope.scope, scope.owner, sel) + svc.done_routes(ctx, vehicle, scope.scope, scope.owner)      # robocze, w trakcie, zakończone
    data = fleet_to_xlsx(vehicle, routes, "osobista" if scope.scope == "personal" else "grupowa", scope.user)
    safe = "".join(ch if ch.isalnum() else "_" for ch in vehicle["name"]) or "auto"
    return RawResponse(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       headers={"Content-Disposition": f"attachment; filename=\"trasy_{safe}_{_date.today():%Y-%m-%d}.xlsx\"; "
                                                       f"filename*=UTF-8''{quote('trasy_' + vehicle['name'] + '.xlsx')}"})


@app.post("/api/vehicles/{vid}/routes", dependencies=[Depends(auth)])
def create_route(vid: int, scope: Scope = Depends()):
    _vehicle(vid)
    rid, var = service().store.create_route(scope.scope, scope.owner, vid, by=scope.user or "—")
    return {"route_id": rid, "variant_id": var}


@app.get("/api/vehicles/{vid}/routes", dependencies=[Depends(auth)])
def route_list(vid: int, status: str | None = None, scope: Scope = Depends()):
    """Lekka lista tras auta (numer, status, warianty) bez liczenia kosztów - np. do wyboru trasy w oknie „Wyślij do Kalkulatora”."""
    svc = service()
    _vehicle(vid)
    if status not in (None, "draft", "active", "done"):
        raise HTTPException(422, "status: draft, active albo done")
    return [{"route_id": r["id"], "code": r["code"], "status": r["status"], "active_variant_id": r["active_variant_id"],
             "variants": [{"id": v["id"], "label": v["label"], "n_orders": v["n_orders"], "active": v["id"] == r["active_variant_id"]}
                          for v in svc.store.list_variants(r["id"])]}
            for r in svc.store.list_routes(scope.scope, scope.owner, vid, status=status)]


@app.get("/api/vehicles/{vid}/done", dependencies=[Depends(auth)])
def done_routes(vid: int, fmt: str | None = None, scope: Scope = Depends()):
    """Zakończone trasy auta (najnowsza pierwsza) - zamrożone migawki z archiwum, bez liczenia tras po drogach."""
    svc = service()
    return fast_json({"routes": svc.done_routes(svc.ctx(fmt), _vehicle(vid), scope.scope, scope.owner)})


@app.delete("/api/routes/{rid}", dependencies=[Depends(auth)])
def delete_route(rid: int, request: Request):
    _guard_route(rid, request)
    service().delete_route(rid)                        # zakończonej trasy (archiwum) nie usuwamy - najpierw trzeba ją wznowić
    return {"ok": True}


# ------------------------------------------------------------------ kierowcy (lista rozwijana na trasie)
@app.get("/api/drivers", dependencies=[Depends(auth)])
def drivers():
    return {"drivers": service().store.list_drivers()}


class DriverBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@app.post("/api/drivers", dependencies=[Depends(auth)])
def add_driver(b: DriverBody):
    try:
        d = service().store.add_driver(b.name)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"driver": d, "drivers": service().store.list_drivers()}


@app.delete("/api/drivers/{driver_id}", dependencies=[Depends(auth)])
def remove_driver(driver_id: int):
    """Zdejmuje kierowcę z listy wyboru; trasy, na których był wybrany, zachowują jego nazwę."""
    service().store.remove_driver(driver_id)
    return {"drivers": service().store.list_drivers()}


class RouteDriverBody(BaseModel):
    driver: str = Field(default="", max_length=60)


@app.put("/api/routes/{rid}/driver", dependencies=[Depends(auth)])
def set_route_driver(rid: int, b: RouteDriverBody, request: Request):
    """Kierowca trasy z listy rozwijanej (puste = nie wybrano). Działa też dla tras zakończonych; zmienia wspólną dniówkę, gdy trasy auta są tego samego dnia."""
    _guard_route(rid, request)
    name = b.driver.strip()
    if name:
        service().store.add_driver(name)                  # kierowca spoza listy (wpisany ręcznie) trafia na listę
    if not service().store.set_route_driver(rid, name):
        raise HTTPException(404, "Nie ma takiej trasy")
    return {"ok": True, "driver": " ".join(name.split())[:60], "drivers": service().store.list_drivers()}


class StatusBody(BaseModel):
    status: str                                        # draft | active | done
    variant_id: int | None = None                      # wariant, który jedzie (start) albo jest końcowy (zakończenie); domyślnie wybrany (⭐)
    force: bool = False                                # zakończ mimo przybliżonych liczb (trasy nie udało się wyznaczyć po drogach)
    format: str | None = None


@app.post("/api/routes/{rid}/status", dependencies=[Depends(auth)])
def set_route_status(rid: int, b: StatusBody, request: Request, scope: Scope = Depends()):
    """Status trasy: ``active`` = rozpocznij (z roboczej) albo wznów (z zakończonej), ``done`` = zakończ (zamraża liczby i zapisuje do archiwum),
    ``draft`` = cofnij do roboczych (z w trakcie albo zakończonej)."""
    _guard_route(rid, request)
    svc = service()
    by = scope.user or "—"
    route = svc.store.get_route(rid)
    if route is None:
        raise StatusConflict(None)
    if b.status == "active":
        if route["status"] == "active":
            return {"status": "active", "route_id": rid}
        done = route["status"] == "done"
        out = svc.reopen_route(rid, by, "active") if done else svc.start_route(rid, by, b.variant_id)
    elif b.status == "draft":
        out = svc.reopen_route(rid, by, "draft") if route["status"] != "draft" else route
    elif b.status == "done":
        out = svc.finish_route(svc.ctx(b.format), rid, by, b.variant_id, b.force)
    else:
        raise HTTPException(422, "status: draft, active albo done")
    return {"status": out["status"], "route_id": rid, "active_variant_id": out["active_variant_id"]}


class Move(BaseModel):
    delta: int = Field(ge=-1, le=1)


@app.post("/api/routes/{rid}/move", dependencies=[Depends(auth)])
def move_route(rid: int, b: Move, request: Request):
    _guard_route(rid, request)
    service().require_status(rid, "draft", "active", what="Zmiana kolejności tras")
    service().store.move_route(rid, b.delta)
    return {"ok": True}


class Reorder(BaseModel):
    index: int = Field(ge=0, le=100000)


@app.post("/api/routes/{rid}/reorder", dependencies=[Depends(auth)])
def reorder_route(rid: int, b: Reorder, request: Request):
    """Przenosi trasę na wskazane miejsce w kolejności pojazdu (przeciąganie wierszy tras)."""
    _guard_route(rid, request)
    service().require_status(rid, "draft", "active", what="Zmiana kolejności tras")
    service().store.reorder_route(rid, b.index)
    return {"ok": True}


class NewVariant(BaseModel):
    copy_from: int | None = None
    label: str = ""


@app.post("/api/routes/{rid}/variants", dependencies=[Depends(auth)])
def add_variant(rid: int, b: NewVariant, request: Request, scope: Scope = Depends()):
    _guard_route(rid, request)
    return {"variant_id": service().add_variant(rid, b.copy_from, b.label, scope.user or "—")}


class Activate(BaseModel):
    variant_id: int


@app.post("/api/routes/{rid}/activate", dependencies=[Depends(auth)])
def activate(rid: int, b: Activate, request: Request):
    _guard_route(rid, request)
    service().activate_variant(rid, b.variant_id)
    return {"ok": True}


@app.delete("/api/variants/{variant_id}", dependencies=[Depends(auth)])
def delete_variant(variant_id: int, request: Request):
    _guard_variant(variant_id, request)
    if not service().delete_variant(variant_id):
        raise HTTPException(409, "Trasa musi mieć co najmniej jeden wariant")
    return {"ok": True}


class LabelBody(BaseModel):
    label: str = Field(max_length=200)


@app.put("/api/variants/{variant_id}/label", dependencies=[Depends(auth)])
def rename_variant(variant_id: int, b: LabelBody, request: Request):
    """Zmiana samej nazwy wariantu (edycja w tabeli) - bez wersji planu, więc nie koliduje z edycjami zleceń."""
    _guard_variant(variant_id, request)
    return {"label": service().rename_variant(variant_id, b.label)}


# ------------------------------------------------------------------ wariant: tabela, mapa, edycje
def _context(variant_id: int, request: Request):
    """(wariant, trasa, trasy auta, auto) - zakres (grupowy/osobisty) wynika z samej trasy."""
    svc = service()
    vrow = svc.store.get_variant(variant_id)
    if vrow is None:
        raise HTTPException(404, "Nie ma takiego wariantu")
    with svc.store._conn() as c:
        rr = c.execute("SELECT scope, owner, vehicle_id FROM routes WHERE id=?", (vrow["route_id"],)).fetchone()
    scope, owner, vid = rr
    _allow(scope, owner, request)
    routes = svc.store.list_routes(scope, owner, vid)
    route = next(r for r in routes if r["id"] == vrow["route_id"])
    return vrow, route, routes, _vehicle(vid)


@app.get("/api/variants/{variant_id}", dependencies=[Depends(auth)])
def variant(variant_id: int, request: Request, fmt: str | None = None):
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    return fast_json(svc.variant_sheet(svc.ctx(fmt), vehicle, routes, route, vrow))


@app.get("/api/routes/{route_id}/compare", dependencies=[Depends(auth)])
def compare_variants(route_id: int, request: Request, fmt: str | None = None):
    """Arkusze wszystkich wariantów trasy (koszty, zysk, km, terminy) - do widoku „Porównanie wariantów"."""
    _guard_route(route_id, request)
    svc = service()
    with svc.store._conn() as c:
        row = c.execute("SELECT scope, owner, vehicle_id FROM routes WHERE id=?", (route_id,)).fetchone()
    scope, owner, vid = row
    routes = svc.store.list_routes(scope, owner, vid)
    route = next(r for r in routes if r["id"] == route_id)
    vehicle, ctx = _vehicle(vid), svc.ctx(fmt)
    vrows = [r for r in (svc.store.get_variant(v["id"]) for v in svc.store.list_variants(route_id)) if r is not None]
    prev = svc.prev_end(ctx, vehicle, routes, route)                                    # koniec poprzedniej trasy liczymy raz dla wszystkich wariantów
    sheets = svc.run_parallel([lambda vrow=vrow: svc.variant_sheet(ctx, vehicle, routes, route, vrow, prev=prev) for vrow in vrows])     # warianty naraz
    return fast_json({"route_id": route_id, "code": route["code"], "active_variant_id": route["active_variant_id"], "variants": sheets})


@app.get("/api/variants/{variant_id}/map", dependencies=[Depends(auth)])
def variant_map(variant_id: int, request: Request, fmt: str | None = None):
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    return fast_json(svc.map_data(svc.ctx(fmt), vehicle, vrow, routes, route))


class OrderEdits(BaseModel):
    version: int
    edits: list[dict]
    format: str | None = None


@app.patch("/api/variants/{variant_id}/orders", dependencies=[Depends(auth)])
def edit_orders(variant_id: int, b: OrderEdits, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    svc = service()
    version, lists = svc.edit_orders_synced(variant_id, b.version, b.edits, scope.user or "—", svc.ctx(b.format))
    return {"version": version, "lists": lists}


class PaidBody(BaseModel):
    version: int
    sections: list[dict]


@app.put("/api/variants/{variant_id}/paid-sections", dependencies=[Depends(auth)])
def paid_sections(variant_id: int, b: PaidBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    return {"version": service().set_paid_sections(variant_id, b.version, b.sections, scope.user or "—")}


class SettingsBody(BaseModel):
    version: int
    label: str | None = None
    note: str | None = None
    start_at: str | None = None


@app.put("/api/variants/{variant_id}/settings", dependencies=[Depends(auth)])
def variant_settings(variant_id: int, b: SettingsBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    return {"version": service().set_settings(variant_id, b.version, b.label, b.note, b.start_at, scope.user or "—")}


# ------------------------------------------------------------------ kolejność punktów, punkty dodatkowe i pośrednie, dane zleceń
@app.get("/api/variants/{variant_id}/stops", dependencies=[Depends(auth)])
def variant_stops(variant_id: int, request: Request, fmt: str | None = None):
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    return svc.stops_data(svc.ctx(fmt), vehicle, vrow, routes, route)


class StopsBody(BaseModel):
    version: int
    order: list[int]
    remove: list[int] = []
    notes: dict[str, str] = {}


@app.put("/api/variants/{variant_id}/stops", dependencies=[Depends(auth)])
def set_stops(variant_id: int, b: StopsBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    return {"version": service().apply_stops(variant_id, b.version, b.order, b.remove, b.notes, scope.user or "—")}


class OptimizeBody(BaseModel):
    format: str | None = None


@app.post("/api/variants/{variant_id}/optimize", dependencies=[Depends(auth)])
def optimize_variant(variant_id: int, request: Request, b: OptimizeBody | None = None):
    """Proponowana najlepsza kolejność punktów trasy (bez zapisu): ``order`` i ``version`` do zapisania przez ``PUT /stops``."""
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    return svc.optimize_stops(svc.ctx(b.format if b else None), vehicle, vrow, routes, route)


@app.get("/api/variants/{variant_id}/suggest", dependencies=[Depends(auth)])
def suggest_for_variant(variant_id: int, request: Request, fmt: str | None = None, detour: float = 250.0, limit: int = 8):
    """„Znajdź doładunek do tej trasy”: zlecenia z puli, które da się wpiąć w trasę (z pozycjami wstawienia i zyskiem po dołożeniu)."""
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    with svc.store._conn() as c:
        scope, owner = c.execute("SELECT scope, owner FROM routes WHERE id=?", (route["id"],)).fetchone()
    return jsonable(svc.suggest_orders(svc.ctx(fmt), vehicle, vrow, routes, route, scope, owner, max(0.0, min(detour, 1000.0)), max(1, min(limit, 20))))


class ToSimBody(BaseModel):
    mode: str = "continue"                # continue = dalej na podstawie wariantu (zlecenia jako posiadane) | return = trasa powrotna od końca wariantu
    format: str | None = None
    return_to: dict | None = None         # {"country", "postal"}: dokąd pojazd ma wrócić po ostatnim rozładunku (puste = baza auta w trybie „return”)


@app.post("/api/variants/{variant_id}/to-simulator", dependencies=[Depends(auth)])
def variant_to_simulator(variant_id: int, b: ToSimBody, request: Request, user: dict | None = Depends(auth)):
    """Przekazuje wariant z Kalkulatora do Symulatora: ustawia stan roboczy Symulatora (zlecenia posiadane, start, data, miejsce powrotu), a wyszukiwanie nowych
    zleceń i ranking robi Symulator. Konto zwykłe pracuje zawsze na własnym formacie (jak stan roboczy Symulatora)."""
    from ltl.sim_service import SimService
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    fmt = user["format_name"] if user is not None and user.get("role") != "admin" else (b.format or (user["format_name"] if user else None))
    try:
        seed = svc.simulator_seed(svc.ctx(fmt), vehicle, vrow, routes, route, b.mode, b.return_to)
    except ValueError as e:
        raise HTTPException(400, {"code": "seed", "message": str(e)})
    return SimService(svc.store).apply_seed(fmt, seed)


@app.post("/api/variants/{variant_id}/recalc", dependencies=[Depends(auth)])
def recalc(variant_id: int, request: Request):
    """„Przelicz trasę ponownie": pomija zapamiętane trasy (też te policzone linią prostą po awarii serwera tras)."""
    _guard_variant(variant_id, request)
    service().recalc()
    return {"ok": True}


class StartBody(BaseModel):
    version: int
    country: str | None = None            # brak kraju i kodu = start automatyczny (koniec poprzedniej trasy auta, a bez niej start pojazdu)
    postal: str | None = None
    city: str = ""
    start_at: str | None = None           # data i godzina wyjazdu z punktu startowego (puste = automatycznie)
    base: bool = False                    # start z bazy auta (miejsce startu pojazdu) mimo poprzedniej trasy
    format: str | None = None


@app.put("/api/variants/{variant_id}/start", dependencies=[Depends(auth)])
def set_start(variant_id: int, b: StartBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    svc = service()
    start = {"country": b.country, "postal": b.postal, "city": b.city} if (b.country or b.postal) else None
    return {"version": svc.set_start(svc.ctx(b.format), variant_id, b.version, start, b.start_at, scope.user or "—", b.base)}


class WaypointBody(BaseModel):
    version: int
    country: str
    postal: str
    city: str = ""
    note: str = ""
    position: int | None = None
    format: str | None = None


@app.post("/api/variants/{variant_id}/waypoints", dependencies=[Depends(auth)])
def add_waypoint(variant_id: int, b: WaypointBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    svc = service()
    return {"version": svc.add_waypoint(svc.ctx(b.format), variant_id, b.version, b.country, b.postal, b.city, b.note, b.position,
                                        scope.user or "—")}


class ViaBody(BaseModel):
    version: int
    action: str
    leg: int | None = None
    id: int | None = None
    lat: float | None = None
    lon: float | None = None
    format: str | None = None


@app.post("/api/variants/{variant_id}/vias", dependencies=[Depends(auth)])
def edit_vias(variant_id: int, b: ViaBody, request: Request, scope: Scope = Depends()):
    """Punkty pośrednie (przeciąganie trasy na mapie): action = add_via | move_via | remove_via | reset."""
    if b.action not in ("add_via", "move_via", "remove_via", "reset"):
        raise HTTPException(422, "action: add_via, move_via, remove_via albo reset")
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id, request)
    event = {k: v for k, v in b.model_dump().items() if k not in ("version", "format") and v is not None}
    return {"version": svc.edit_vias(svc.ctx(b.format), vehicle, variant_id, b.version, event, scope.user or "—", routes, route)}


class OrderData(BaseModel):
    version: int
    fields: dict
    format: str | None = None


@app.patch("/api/variants/{variant_id}/orders/{order_id}/data", dependencies=[Depends(auth)])
def edit_order_data(variant_id: int, order_id: str, b: OrderData, request: Request, scope: Scope = Depends()):
    """Poprawa danych zlecenia: kody pocztowe, daty, LDM, waga, cena, zleceniodawca, uwaga."""
    _guard_variant(variant_id, request)
    svc = service()
    return svc.update_order_data(svc.ctx(b.format), variant_id, b.version, order_id, b.fields, scope.user or "—")


class ParseOrderBody(BaseModel):
    text: str = Field(max_length=200_000)
    format: str | None = None


@app.post("/api/orders/parse", dependencies=[Depends(auth)])
def parse_exchange_order(b: ParseOrderBody):
    """Oferta skopiowana z giełdy (Timocom, Trans.eu) -> pola zlecenia do formularza „Dodaj zlecenie”; nic nie zapisuje."""
    svc = service()
    return fast_json(svc.parse_exchange_text(svc.ctx(b.format), b.text))


class VersionBody(BaseModel):
    version: int


@app.post("/api/variants/{variant_id}/clear", dependencies=[Depends(auth)])
def clear_variant(variant_id: int, b: VersionBody, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    return {"version": service().clear_variant(variant_id, b.version, scope.user or "—")}


class CopyBody(BaseModel):
    to_scope: str


@app.post("/api/variants/{variant_id}/copy", dependencies=[Depends(auth)])
def copy_variant(variant_id: int, b: CopyBody, request: Request, scope: Scope = Depends()):
    """Kopiuje wariant jako nową trasę tego samego auta w drugim trybie pracy (grupowy <-> osobisty)."""
    if b.to_scope not in ("group", "personal"):
        raise HTTPException(422, "to_scope: group albo personal")
    _guard_variant(variant_id, request)
    vrow, route, _routes, vehicle = _context(variant_id, request)
    if b.to_scope == "personal" and not scope.key:
        raise HTTPException(400, "Kopiowanie do pracy osobistej wymaga imienia")
    rid, var = service().copy_variant(variant_id, vehicle["id"], b.to_scope, scope.key if b.to_scope == "personal" else "", scope.user or "—")
    return {"route_id": rid, "variant_id": var}


# ------------------------------------------------------------------ pula zleceń z Symulatora (dodawanie do tras)
@app.get("/api/pool", dependencies=[Depends(auth)])
def pool(fmt: str | None = None):
    svc = service()
    ctx = svc.ctx(fmt)
    name = ctx.fmt
    rows, saved_at = svc.store.get_pool(name)
    for r in rows:                                    # ciężkie oferty (więcej ton na 1 LDM niż norma z ustawień) są tylko zaznaczone w tabeli - nie są wykluczane
        r["heavy"] = cargo.is_heavy(r.get("weight_t"), r.get("ldm"), ctx.cargo.warn_t_per_ldm, r.get("load_type", ""))
        r["t_per_ldm"] = cargo.t_per_ldm_of(r.get("weight_t"), r.get("ldm"))
        quality.annotate_row(r)                       # rozładunek przed załadunkiem / zamieniona waga i LDM: zlecenie zostaje, tylko zaznaczone
    return fast_json({"format": name, "saved_at": saved_at, "orders": rows,
                      "cargo": {"warn": ctx.cargo.warn_t_per_ldm, "t_per_ldm": ctx.cargo.t_per_ldm}})


class PoolEdit(BaseModel):
    expect: dict                       # kraje i kody zlecenia sprzed zmiany (numery zleceń powtarzają się między wczytaniami ofert)
    fields: dict
    format: str | None = None


class OrderDbEdit(BaseModel):
    fields: dict
    origin: str = "sim"                  # skąd poprawka: sim (tabele Symulatora) | history (historia ofert) | calc
    format: str | None = None            # format, którego pulę i stan roboczy wywołujący zmienił już sam (Symulator)


@app.patch("/api/orders/{uid}", dependencies=[Depends(auth)])
def edit_order_db(uid: str, b: OrderDbEdit, scope: Scope = Depends()):
    """Jedna baza zleceń: poprawka zlecenia po stałym identyfikatorze trafia do historii ofert, zapisanych tabel, puli i stanów roboczych oraz planów tras
    roboczych i w trakcie (zakończone są zamrożone). Wywołują ją tabele Symulatora i historia ofert (Kalkulator korzysta z tej samej ścieżki po stronie serwera)."""
    svc = service()
    try:
        return jsonable(svc.edit_order_db(svc.ctx(b.format), uid, b.fields, b.origin, scope.user or "—"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/orders/{uid}/changes", dependencies=[Depends(auth)])
def order_changes(uid: str):
    """Dziennik zmian zlecenia: kto, kiedy, skąd i co poprawił."""
    return {"changes": service().store.order_changes(uid)}


@app.patch("/api/pool/orders/{order_id}", dependencies=[Depends(auth)])
def edit_pool_order(order_id: str, b: PoolEdit, scope: Scope = Depends()):
    """Edycja zlecenia bezpośrednio w tabeli „Zlecenia z wyszukiwania”: zapisuje się w puli i we wczytanych ofertach Symulatora."""
    svc = service()
    return jsonable(svc.edit_pool_order(svc.ctx(b.format), order_id, b.expect, b.fields, scope.user or "—"))


class AddOrders(BaseModel):
    version: int
    order_ids: list[str] = []
    manual: list[dict] = []
    format: str | None = None
    stops: list[dict] = []             # kolejność przystanków dodawanych zleceń (np. z wariantu Symulatora): {"kind": "L"|"U", "order_id"}
    insert: dict | None = None         # zlecenie wstawione w środek trasy: {"order_id", "load_at", "unload_at"} (pozycje z ``GET /suggest``)
    start: dict | None = None          # własny punkt startowy trasy {"country", "postal", "city"} (np. punkt początkowy wariantu z Symulatora)
    start_at: str | None = None        # data i godzina wyjazdu z tego punktu (ISO; puste = automatycznie); tylko razem z ``start``


@app.post("/api/variants/{variant_id}/orders", dependencies=[Depends(auth)])
def add_orders(variant_id: int, b: AddOrders, request: Request, scope: Scope = Depends()):
    _guard_variant(variant_id, request)
    svc = service()
    ctx = svc.ctx(b.format)
    new_start = svc.start_point(ctx, b.start) if b.start else None                   # błędny kraj/kod = 400 przed jakąkolwiek zmianą
    start_at = validate.stamp(b.start_at, "Data wyjazdu") if b.start else None
    wanted = {oid: n for n, oid in enumerate(b.order_ids)}
    rows = sorted((r for r in svc.store.get_pool(ctx.fmt)[0] if r.get("id") in wanted), key=lambda r: wanted[r["id"]])      # kolejność jak w prośbie (np. załadunków wariantu)
    rows = [{**r, "price_eur": r.get("price_used_eur") or r.get("price_eur"), "dispatcher": scope.user, "pool_fmt": ctx.fmt,       # skąd zlecenie: edycje wrócą na tę listę
             "price_estimated": r.get("price_kind") == "szacunek",           # cena szacunkowa z Symulatora zostaje oznaczona także w trasie
             "price_note": r.get("price_note") or "" if r.get("price_kind") == "szacunek" else "",
             "price_rule": r.get("price_rule") or "" if r.get("price_kind") == "szacunek" else ""} for r in rows]

    def mutate(plan: dict) -> None:
        taken = set(ws.order_ids(plan))
        manual = []
        for m in b.manual:                                    # zlecenie wpisane ręcznie: numer M1, M2… i współrzędne z kodów
            m = validate.order_values(m)                       # ujemne, nieczytelne wartości i daty spoza zakresu = błąd, nic się nie zapisuje
            if not m.get("id") and not m.get("uid") and validate.dates_reversed(m.get("load_date"), m.get("unload_date")):
                raise ValueError("Data rozładunku jest przed datą załadunku.")            # (przywracane i przenoszone zlecenia tylko ostrzegają)
            n = 1
            while f"M{n}" in taken:
                n += 1
            m["id"] = (m.get("id") or f"M{n}").strip()
            taken.add(m["id"])
            if not m.get("ldm") and not m.get("weight_t"):                  # brak LDM i wagi = cała naczepa (jak w Symulatorze), żeby limit auta był sprawdzany
                m["ldm"], m["weight_t"] = parsers.FULL_TRUCK_LDM, parsers.FULL_TRUCK_TONS
                m["note"] = (str(m.get("note") or "") + " Brak LDM i wagi: przyjęto całą naczepę (13,6 LDM / 24 t) - popraw w tabeli.").strip()
            if ctx.cargo.t_per_ldm and m.get("weight_t"):                  # 1 LDM = 1,75 t: waga większa niż wynika z LDM podnosi LDM
                fixed = cargo.effective_ldm(m.get("ldm"), m.get("weight_t"), ctx.cargo.t_per_ldm)
                if fixed is not None:
                    m["ldm"] = fixed
            for side in ("start", "end"):
                if m.get(f"{side}_country") and m.get(f"{side}_postal") and m.get(f"{side}_lat") is None:
                    m[f"{side}_lat"], m[f"{side}_lon"] = ctx.geocode(m[f"{side}_country"].upper(), m[f"{side}_postal"])
            m.setdefault("dispatcher", scope.user)
            manual.append(m)
        ins = b.insert or {}
        at_rows = [r for r in rows if ins and r.get("id") == ins.get("order_id")]
        rest = rows
        if at_rows:                                           # dołożenie w najlepsze miejsce trasy (a nie na jej koniec)
            n = len(plan["stops"])
            li, ui = int(ins.get("load_at", n)), int(ins.get("unload_at", n))
            if not (0 <= li <= ui <= n) or ws.insert_order(plan, at_rows[0], li, ui) is None:
                raise ValueError("Nie można wstawić zlecenia w tym miejscu (trasa zmieniła się albo numer jest zajęty).")
            rest = [r for r in rows if r is not at_rows[0]]
        ws.add_orders(plan, rest + manual, [(x.get("kind"), x.get("order_id")) for x in b.stops])
        if new_start is not None:                             # ten sam punkt początkowy co w wariancie Symulatora (i data wyjazdu, gdy ręczna)
            ws.apply_start(plan, new_start, False, start_at)
    version = svc.edit_variant(variant_id, b.version, mutate, scope.user or "—")
    return {"version": version, "problems": svc.plan_problems(variant_id)}


@app.delete("/api/variants/{variant_id}/orders/{order_id}", dependencies=[Depends(auth)])
def remove_order(variant_id: int, order_id: str, version: int, request: Request, scope: Scope = Depends()):
    """Usuwa zlecenie z wariantu. Zwraca też usunięte zlecenie (``removed``), żeby front mógł je przywrócić („Cofnij”)."""
    _guard_variant(variant_id, request)
    removed: dict = {}

    def mutate(plan: dict) -> None:
        removed.update(next((o for o in plan["orders"] if o["id"] == order_id), {}))
        ws.remove_order(plan, order_id)
    return {"version": service().edit_variant(variant_id, version, mutate, scope.user or "—"), "removed": removed}


class MoveOrder(BaseModel):
    to_variant: int
    version: int
    to_version: int
    at: dict | None = None


@app.post("/api/variants/{variant_id}/orders/{order_id}/move", dependencies=[Depends(auth)])
def move_order(variant_id: int, order_id: str, b: MoveOrder, request: Request, scope: Scope = Depends()):
    """Przenosi zlecenie na inną trasę (przeciągnięcie wiersza): atomowo, z kontrolą wersji obu wariantów."""
    _guard_variant(variant_id, request)
    _guard_variant(b.to_variant, request)
    try:
        v, to_v, was = service().move_order(variant_id, b.to_variant, order_id, b.version, b.to_version, scope.user or "—", b.at)
    except ValueError as e:
        raise HTTPException(409, {"code": "move", "message": str(e)})
    return {"version": v, "to_version": to_v, "at": was}


# ------------------------------------------------------------------ archiwum zakończonych tras (do analiz)
def _date_param(v: str | None, name: str) -> str | None:
    if not v:
        return None
    try:
        return datetime.strptime(v, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise HTTPException(422, f"{name}: data w formacie RRRR-MM-DD")


def _archive_rows(scope: "Scope", vehicle_id: int | None, date_from: str | None, date_to: str | None, with_orders: bool = False, with_countries: bool = False):
    store = service().store
    routes = store.archive_routes(scope.scope, scope.owner, vehicle_id, _date_param(date_from, "date_from"), _date_param(date_to, "date_to"))
    ids = [r["route_id"] for r in routes]
    rows = store.archive_orders(ids) if with_orders else []
    return routes, rows, (store.archive_countries(ids) if with_countries else [])


@app.get("/api/archive", dependencies=[Depends(auth)])
def archive(vehicle_id: int | None = None, date_from: str | None = None, date_to: str | None = None, orders: bool = False, scope: Scope = Depends()):
    """Archiwum zakończonych tras trybu pracy: rekordy tras (płaskie kolumny do analiz), sumy i - na życzenie - ich zlecenia. Filtr: auto i daty zakończenia."""
    routes, rows, _ = _archive_rows(scope, vehicle_id, date_from, date_to, orders)
    out = {"routes": routes, "totals": arch.totals(routes)}
    if orders:
        meta = {r["route_id"]: r for r in routes}
        out["orders"] = [{**o, "route_code": meta[o["route_id"]]["code"], "vehicle": meta[o["route_id"]]["vehicle"]} for o in rows]
    return fast_json(out)


@app.get("/api/archive/export.xlsx", dependencies=[Depends(auth)])
def archive_xlsx(vehicle_id: int | None = None, date_from: str | None = None, date_to: str | None = None, scope: Scope = Depends()):
    """Excel z archiwum: arkusze „Trasy”, „Zlecenia”, „Założenia” i „Informacje” (jedno zlecenie = jeden wiersz - gotowe do tabel przestawnych)."""
    routes, orders, countries = _archive_rows(scope, vehicle_id, date_from, date_to, True, True)
    data = arch.archive_to_xlsx(routes, orders, "osobista" if scope.scope == "personal" else "grupowa", scope.user, countries)
    return RawResponse(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       headers={"Content-Disposition": f"attachment; filename=\"archiwum_tras_{datetime.now():%Y-%m-%d}.xlsx\""})


@app.get("/api/archive/export.csv", dependencies=[Depends(auth)])
def archive_csv(kind: str = "routes", vehicle_id: int | None = None, date_from: str | None = None, date_to: str | None = None, scope: Scope = Depends()):
    """CSV z archiwum (średniki, BOM): ``kind`` = routes (jedna trasa = wiersz), orders (jedno zlecenie = wiersz) albo countries (trasa x kraj: km, myto, paliwo)."""
    if kind not in ("routes", "orders", "countries"):
        raise HTTPException(422, "kind: routes, orders albo countries")
    routes, orders, countries = _archive_rows(scope, vehicle_id, date_from, date_to, kind == "orders", kind == "countries")
    data = arch.archive_to_csv({"routes": routes, "orders": orders, "countries": countries}[kind], kind, routes)
    return RawResponse(content=data, media_type="text/csv; charset=utf-8",
                       headers={"Content-Disposition": f"attachment; filename=\"archiwum_{kind}_{datetime.now():%Y-%m-%d}.csv\""})


# ------------------------------------------------------------------ zapisane widoki tabeli
class ViewBody(BaseModel):
    data: dict
    is_default: bool = False


@app.get("/api/views", dependencies=[Depends(auth)])
def list_views(scope: Scope = Depends()):
    """Widoki tabeli (kolumny, filtry, sortowanie) bieżącego użytkownika; bez konta i imienia - wspólne."""
    return service().store.list_views(scope.key)


@app.put("/api/views/{name}", dependencies=[Depends(auth)])
def save_view(name: str, b: ViewBody, scope: Scope = Depends()):
    return {"name": service().store.save_view(scope.key, name, b.data, b.is_default)}


@app.post("/api/views/default", dependencies=[Depends(auth)])
def default_view(b: dict, scope: Scope = Depends()):
    service().store.set_default_view(scope.key, b.get("name") or None)
    return {"ok": True}


@app.delete("/api/views/{name}", dependencies=[Depends(auth)])
def delete_view(name: str, scope: Scope = Depends()):
    service().store.delete_view(scope.key, name)
    return {"ok": True}


# ------------------------------------------------------------------ frontend (zbudowany React), jeśli jest
_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if _DIST.exists():
    class _ImmutableAssets(StaticFiles):
        """Pliki z hashem w nazwie (Vite) nigdy się nie zmieniają - przeglądarka trzyma je w pamięci podręcznej."""
        async def get_response(self, path, scope):
            r = await super().get_response(path, scope)
            if r.status_code == 200:
                r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return r

    app.mount("/assets", _ImmutableAssets(directory=_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (_DIST / path).resolve()
        ok = bool(path) and f.is_file() and _DIST.resolve() in f.parents      # tylko pliki z katalogu aplikacji (bez ../)
        return FileResponse(f if ok else _DIST / "index.html", headers={"Cache-Control": "no-cache"})
