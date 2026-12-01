"""API Workspace (FastAPI) dla frontendu React. Uruchomienie: ``uvicorn api.app:app --port 8502``.

Dane i obliczenia pochodzą z modułów ``ltl`` (ta sama baza SQLite co Kalkulator). Tożsamość użytkownika to nagłówek ``X-User``
(jak imię w Streamlit: tryb osobisty rozdziela dane po imieniu, bez hasła). Opcjonalne wspólne hasło: ``APP_PASSWORD``."""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
from urllib.parse import unquote

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ltl import workspace as ws
from ltl.auth import password_ok
from ltl.storage import InvalidName, NameExists, PlanConflict, Store
from ltl.ws_service import WorkspaceService, jsonable

app = FastAPI(title="Symulator tras LTL - Workspace API")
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


# ------------------------------------------------------------------ hasło (opcjonalne)
def _token() -> str:
    pw = os.environ.get("APP_PASSWORD", "")
    return hmac.new(pw.encode(), b"ltl-workspace", hashlib.sha256).hexdigest()


def auth(request: Request) -> None:
    if os.environ.get("APP_PASSWORD") and not hmac.compare_digest(request.cookies.get("ltl_auth", ""), _token()):
        raise HTTPException(401, "Wymagane logowanie")


class Login(BaseModel):
    password: str


@app.post("/api/login")
def login(body: Login, response: Response):
    pw = os.environ.get("APP_PASSWORD", "")
    if pw and not password_ok(body.password, pw):
        raise HTTPException(401, "Nieprawidłowe hasło")
    if pw:
        response.set_cookie("ltl_auth", _token(), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return {"ok": True, "password_required": bool(pw)}


@app.get("/api/session")
def session(request: Request):
    need = bool(os.environ.get("APP_PASSWORD"))
    ok = (not need) or hmac.compare_digest(request.cookies.get("ltl_auth", ""), _token())
    return {"password_required": need, "authenticated": ok}


# ------------------------------------------------------------------ błędy
@app.exception_handler(PlanConflict)
async def _conflict(_: Request, e: PlanConflict):
    cur = e.current or {}
    return JSONResponse(status_code=409, content=jsonable({
        "code": "conflict" if e.current else "gone",
        "message": ("Wariant został w międzyczasie zmieniony" + (f" ({cur.get('updated_by') if cur.get('updated_by') not in (None, '', '—') else 'inna osoba'})" if cur else "")
                    if e.current else "Ten wariant został usunięty"),
        "current": {"version": cur.get("version"), "updated_by": cur.get("updated_by"), "updated_at": cur.get("updated_at")} if cur else None}))


@app.exception_handler(NameExists)
async def _name_exists(_: Request, e: NameExists):
    return JSONResponse(status_code=409, content={"code": "name_exists", "message": str(e)})


@app.exception_handler(InvalidName)
async def _invalid_name(_: Request, e: InvalidName):
    return JSONResponse(status_code=422, content={"code": "invalid_name", "message": str(e)})


# ------------------------------------------------------------------ tożsamość i zakres danych
class Scope:
    def __init__(self, scope: str = "group", x_user: str = Header(default="")):
        if scope not in ("group", "personal"):
            raise HTTPException(422, "scope: group albo personal")
        self.user = " ".join(unquote(x_user).split())          # frontend koduje imię (nagłówki HTTP: tylko ASCII)
        if scope == "personal" and not self.user:
            raise HTTPException(400, "Tryb osobisty wymaga imienia (nagłówek X-User)")
        self.scope = scope
        self.owner = self.user.casefold() if scope == "personal" else ""


def _vehicle(vid: int) -> dict:
    v = service().vehicle(vid)
    if v is None:
        raise HTTPException(404, "Nie ma takiego pojazdu")
    return v


# ------------------------------------------------------------------ konfiguracja, pojazdy
@app.get("/api/config", dependencies=[Depends(auth)])
def config(fmt: str | None = None):
    svc = service()
    c = svc.ctx(fmt)
    return {"formats": svc.formats(), "format": c.fmt, "pay_statuses": list(ws.PAY_STATUSES), "pay_terms": list(ws.PAY_TERMS),
            "paid_kinds": ["Prom", "Pociąg", "Tunel", "Inny"],
            "calculator_url": os.environ.get("CALCULATOR_URL", ""),
            "settings": {"fuel_price_eur": c.cost.fuel_price_eur, "fuel_l_per_100km": c.cost.fuel_l_per_100km,
                         "day_cost_eur": c.cost.day_cost_eur, "toll_eur_per_km": c.cost.toll_eur_per_km,
                         "avg_speed_kmh": c.cost.avg_speed_kmh, "provider": c.rcfg.provider}}


@app.get("/api/vehicles", dependencies=[Depends(auth)])
def vehicles(scope: Scope = Depends()):
    svc = service()
    overview = svc.store.routes_overview(scope.scope, scope.owner)
    return [{**v, **overview.get(v["id"], {"n_routes": 0, "n_orders": 0})} for v in svc.vehicles()]


class VehicleBody(BaseModel):
    name: str
    note: str = ""
    body: str = ""
    max_ldm: float = 13.6
    max_weight_t: float = 24.0
    start_country: str = ""
    start_postal: str = ""
    start_city: str = ""


@app.post("/api/vehicles", dependencies=[Depends(auth)])
def create_vehicle(b: VehicleBody):
    return {"id": service().store.save_vehicle(None, **b.model_dump())}


@app.put("/api/vehicles/{vid}", dependencies=[Depends(auth)])
def update_vehicle(vid: int, b: VehicleBody):
    _vehicle(vid)
    service().store.save_vehicle(vid, **b.model_dump())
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
    return {"routes": svc.fleet(svc.ctx(fmt), _vehicle(vid), scope.scope, scope.owner, sel)}


@app.post("/api/vehicles/{vid}/routes", dependencies=[Depends(auth)])
def create_route(vid: int, scope: Scope = Depends()):
    _vehicle(vid)
    rid, var = service().store.create_route(scope.scope, scope.owner, vid, by=scope.user or "—")
    return {"route_id": rid, "variant_id": var}


@app.delete("/api/routes/{rid}", dependencies=[Depends(auth)])
def delete_route(rid: int):
    service().store.delete_route(rid)
    return {"ok": True}


class Move(BaseModel):
    delta: int = Field(ge=-1, le=1)


@app.post("/api/routes/{rid}/move", dependencies=[Depends(auth)])
def move_route(rid: int, b: Move):
    service().store.move_route(rid, b.delta)
    return {"ok": True}


class NewVariant(BaseModel):
    copy_from: int | None = None
    label: str = ""


@app.post("/api/routes/{rid}/variants", dependencies=[Depends(auth)])
def add_variant(rid: int, b: NewVariant, scope: Scope = Depends()):
    svc = service()
    data = None
    if b.copy_from:
        src = svc.store.get_variant(b.copy_from)
        if src is None or src["route_id"] != rid:
            raise HTTPException(404, "Nie ma wariantu do skopiowania")
        data = src["data"]
    return {"variant_id": svc.store.add_variant(rid, data, label=b.label, by=scope.user or "—")}


class Activate(BaseModel):
    variant_id: int


@app.post("/api/routes/{rid}/activate", dependencies=[Depends(auth)])
def activate(rid: int, b: Activate):
    service().store.set_active_variant(rid, b.variant_id)
    return {"ok": True}


@app.delete("/api/variants/{variant_id}", dependencies=[Depends(auth)])
def delete_variant(variant_id: int):
    if not service().store.delete_variant(variant_id):
        raise HTTPException(409, "Trasa musi mieć co najmniej jeden wariant")
    return {"ok": True}


# ------------------------------------------------------------------ wariant: tabela, mapa, edycje
def _context(variant_id: int):
    """(wariant, trasa, trasy auta, auto) - zakres (grupowy/osobisty) wynika z samej trasy."""
    svc = service()
    vrow = svc.store.get_variant(variant_id)
    if vrow is None:
        raise HTTPException(404, "Nie ma takiego wariantu")
    with svc.store._conn() as c:
        rr = c.execute("SELECT scope, owner, vehicle_id FROM routes WHERE id=?", (vrow["route_id"],)).fetchone()
    scope, owner, vid = rr
    routes = svc.store.list_routes(scope, owner, vid)
    route = next(r for r in routes if r["id"] == vrow["route_id"])
    return vrow, route, routes, _vehicle(vid)


@app.get("/api/variants/{variant_id}", dependencies=[Depends(auth)])
def variant(variant_id: int, fmt: str | None = None):
    svc = service()
    vrow, route, routes, vehicle = _context(variant_id)
    return svc.variant_sheet(svc.ctx(fmt), vehicle, routes, route, vrow)


@app.get("/api/variants/{variant_id}/map", dependencies=[Depends(auth)])
def variant_map(variant_id: int, fmt: str | None = None):
    svc = service()
    vrow, _route, _routes, vehicle = _context(variant_id)
    return svc.map_data(svc.ctx(fmt), vehicle, vrow)


class OrderEdits(BaseModel):
    version: int
    edits: list[dict]


@app.patch("/api/variants/{variant_id}/orders", dependencies=[Depends(auth)])
def edit_orders(variant_id: int, b: OrderEdits, scope: Scope = Depends()):
    return {"version": service().edit_orders(variant_id, b.version, b.edits, scope.user or "—")}


class PaidBody(BaseModel):
    version: int
    sections: list[dict]


@app.put("/api/variants/{variant_id}/paid-sections", dependencies=[Depends(auth)])
def paid_sections(variant_id: int, b: PaidBody, scope: Scope = Depends()):
    return {"version": service().set_paid_sections(variant_id, b.version, b.sections, scope.user or "—")}


class SettingsBody(BaseModel):
    version: int
    label: str | None = None
    note: str | None = None
    start_at: str | None = None


@app.put("/api/variants/{variant_id}/settings", dependencies=[Depends(auth)])
def variant_settings(variant_id: int, b: SettingsBody, scope: Scope = Depends()):
    return {"version": service().set_settings(variant_id, b.version, b.label, b.note, b.start_at, scope.user or "—")}


# ------------------------------------------------------------------ pula zleceń z Kalkulatora (dodawanie do tras)
@app.get("/api/pool", dependencies=[Depends(auth)])
def pool(fmt: str | None = None):
    svc = service()
    name = svc.ctx(fmt).fmt
    rows, saved_at = svc.store.get_pool(name)
    return {"format": name, "saved_at": saved_at, "orders": rows}


class AddOrders(BaseModel):
    version: int
    order_ids: list[str] = []
    manual: list[dict] = []
    format: str | None = None


@app.post("/api/variants/{variant_id}/orders", dependencies=[Depends(auth)])
def add_orders(variant_id: int, b: AddOrders, scope: Scope = Depends()):
    svc = service()
    ctx = svc.ctx(b.format)
    rows = [r for r in svc.store.get_pool(ctx.fmt)[0] if r.get("id") in set(b.order_ids)]
    rows = [{**r, "price_eur": r.get("price_used_eur") or r.get("price_eur"), "dispatcher": scope.user} for r in rows]

    def mutate(plan: dict) -> None:
        taken = set(ws.order_ids(plan))
        manual = []
        for m in b.manual:                                    # zlecenie wpisane ręcznie: numer M1, M2… i współrzędne z kodów
            m = dict(m)
            n = 1
            while f"M{n}" in taken:
                n += 1
            m["id"] = (m.get("id") or f"M{n}").strip()
            taken.add(m["id"])
            for side in ("start", "end"):
                if m.get(f"{side}_country") and m.get(f"{side}_postal") and m.get(f"{side}_lat") is None:
                    m[f"{side}_lat"], m[f"{side}_lon"] = ctx.geocode(m[f"{side}_country"].upper(), m[f"{side}_postal"])
            m.setdefault("dispatcher", scope.user)
            manual.append(m)
        ws.add_orders(plan, rows + manual)
    return {"version": svc.edit_variant(variant_id, b.version, mutate, scope.user or "—")}


@app.delete("/api/variants/{variant_id}/orders/{order_id}", dependencies=[Depends(auth)])
def remove_order(variant_id: int, order_id: str, version: int, scope: Scope = Depends()):
    return {"version": service().edit_variant(variant_id, version, lambda p: ws.remove_order(p, order_id), scope.user or "—")}


# ------------------------------------------------------------------ frontend (zbudowany React), jeśli jest
_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = _DIST / path
        return FileResponse(f if path and f.is_file() else _DIST / "index.html")
