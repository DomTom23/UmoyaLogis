"""Endpointy Symulatora (React): ustawienia, wczytanie ofert, kwalifikacja zleceń i ranking wariantów (``ltl.sim_service``)."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ltl.sim_service import AnalysisGone, SimService
from ltl.storage import InvalidName, NameExists


class SettingsBody(BaseModel):
    format: str | None = None
    values: dict = {}
    rules: list[dict] | None = None


class FormatBody(BaseModel):
    name: str
    from_format: str | None = None


class FileIn(BaseModel):
    name: str
    data: str                        # base64


class SourceIn(BaseModel):
    name: str
    text: str


class ParseBody(BaseModel):
    format: str | None = None
    text: str = ""
    files: list[FileIn] = []
    drop_no_price: bool = False
    keep_history: bool = True
    current: list[dict] | None = None
    sources: list[SourceIn] = []


class AnalyzeBody(BaseModel):
    format: str | None = None
    orders: list[dict]
    online: bool = True
    removed: list[str] = []


class SearchBody(BaseModel):
    analysis_id: str
    format: str | None = None
    origin: dict | None = None
    start_at: str | None = None
    banned: list[str] = []
    points: list[dict] = []


class WorkspaceBody(BaseModel):
    format: str | None = None
    data: dict


class TableBody(BaseModel):
    name: str
    orders: list[dict]
    overwrite: bool = False


class HistoryBody(BaseModel):
    clients: list[str] = []
    text: str = ""
    from_countries: list[str] = []
    to_countries: list[str] = []
    date_from: str | None = None
    date_to: str | None = None
    outcome: str = ""
    from_codes: str = ""
    to_codes: str = ""
    limit: int = 3000


class HistoryChanges(BaseModel):
    changes: list[dict]


class GeoBody(BaseModel):
    codes: list[dict]


def make_router(auth, get_store) -> APIRouter:
    """``auth``: zależność zwracająca konto (albo None w trybie otwartym); ``get_store``: funkcja zwracająca bazę."""
    router = APIRouter(prefix="/api/sim", dependencies=[Depends(auth)])
    cache: dict = {}

    def sim() -> SimService:
        store = get_store()
        if cache.get("store") is not store:                      # nowa baza (testy) = nowa usługa i nowe analizy
            cache["store"], cache["svc"] = store, SimService(store, os.environ.get("VALHALLA_URL"))
        return cache["svc"]

    def fmt_of(fmt: str | None, user: dict | None) -> str | None:
        return fmt or (user["format_name"] if user else None)

    def is_admin(user: dict | None) -> bool:
        return user is None or user.get("role") == "admin"

    def gone(e: AnalysisGone):
        raise HTTPException(410, {"code": "gone", "message": "Analiza wygasła - wczytaj dane od nowa."})

    @router.get("/settings")
    def get_settings(fmt: str | None = None, user: dict | None = Depends(auth)):
        return sim().settings_state(fmt_of(fmt, user), is_admin(user))


    @router.put("/settings")
    def put_settings(b: SettingsBody, user: dict | None = Depends(auth)):
        return sim().save_settings(fmt_of(b.format, user), b.values, b.rules, is_admin(user))


    @router.post("/formats")
    def create_format(b: FormatBody, user: dict | None = Depends(auth)):
        try:
            name = sim().create_format(b.name, fmt_of(b.from_format, user))
        except (InvalidName, NameExists) as e:
            raise HTTPException(400, {"code": "format", "message": str(e)})
        return sim().settings_state(name, is_admin(user))

    @router.delete("/formats/{name}")
    def delete_format(name: str, user: dict | None = Depends(auth)):
        if user is not None and user["format_name"] == name:
            raise HTTPException(400, {"code": "format", "message": "To format Twojego konta - nie można go usunąć."})
        sim().delete_format(name)
        return {"ok": True}

    @router.get("/example")
    def example():
        return {"text": sim().example()}


    @router.post("/parse")
    def parse(b: ParseBody, user: dict | None = Depends(auth)):
        return sim().parse(fmt_of(b.format, user), b.text, [f.model_dump() for f in b.files], b.drop_no_price, b.keep_history, b.current,
                       [x.model_dump() for x in b.sources])


    @router.post("/analyze")
    def analyze(b: AnalyzeBody, user: dict | None = Depends(auth)):
        return sim().analyze(fmt_of(b.format, user), b.orders, b.online, b.removed)


    @router.post("/search")
    def search(b: SearchBody, user: dict | None = Depends(auth)):
        try:
            return sim().search(b.analysis_id, fmt_of(b.format, user), b.origin, b.start_at, b.banned, b.points)
        except AnalysisGone as e:
            gone(e)

    @router.get("/analysis/{aid}/map")
    def variant_map(aid: str, kind: str, key: str):
        try:
            return sim().variant_map(aid, kind, key)
        except AnalysisGone as e:
            gone(e)

    @router.get("/analysis/{aid}/ghosts")
    def ghosts(aid: str, kind: str, key: str):
        try:
            return {"ghosts": sim().variant_ghosts(aid, kind, key)}
        except AnalysisGone as e:
            gone(e)

    @router.get("/workspace")
    def get_workspace(fmt: str | None = None, user: dict | None = Depends(auth)):
        return sim().get_workspace(fmt_of(fmt, user))

    @router.put("/workspace")
    def put_workspace(b: WorkspaceBody, user: dict | None = Depends(auth)):
        return {"rev": sim().save_workspace(fmt_of(b.format, user), b.data)}

    @router.delete("/workspace")
    def delete_workspace(fmt: str | None = None, user: dict | None = Depends(auth)):
        sim().clear_workspace(fmt_of(fmt, user))
        return {"ok": True}

    @router.get("/tables")
    def tables():
        return {"tables": sim().list_tables()}

    @router.post("/tables")
    def save_table(b: TableBody):
        try:
            return {"name": sim().save_table(b.name, b.orders, b.overwrite), "tables": sim().list_tables()}
        except NameExists:
            raise HTTPException(409, {"code": "exists", "message": f"Tabela „{b.name.strip()}” już istnieje - zaznacz „Nadpisz” albo wybierz inną nazwę."})
        except InvalidName as e:
            raise HTTPException(400, {"code": "name", "message": str(e)})

    @router.get("/tables/{name}")
    def load_table(name: str):
        try:
            return {"orders": sim().load_table(name)}
        except KeyError:
            raise HTTPException(404, {"code": "missing", "message": f"Nie znaleziono tabeli „{name}”."})

    @router.delete("/tables/{name}")
    def delete_table(name: str):
        return {"deleted": sim().delete_table(name), "tables": sim().list_tables()}

    @router.get("/history/count")
    def history_count():
        return {"total": get_store().history_count()}

    @router.post("/history")
    def history(b: HistoryBody):
        return sim().history(b.model_dump())

    @router.patch("/history")
    def update_history(b: HistoryChanges):
        return {"updated": sim().update_history(b.changes)}

    @router.post("/geo/manual")
    def geo_manual(b: GeoBody):
        return sim().set_manual_coords(b.codes)

    @router.get("/analysis/{aid}/orders")
    def variant_orders(aid: str, ids: str):
        try:
            return {"orders": sim().variant_orders(aid, [i for i in ids.split(",") if i])}
        except AnalysisGone as e:
            gone(e)

    return router
