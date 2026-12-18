"""Endpointy Symulatora (React): ustawienia, wczytanie ofert, kwalifikacja zleceń i ranking wariantów (``ltl.sim_service``)."""
from __future__ import annotations

import os
import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.fastjson import fast_json
from ltl import nbp
from ltl.accounts import Accounts
from ltl.sim_service import AnalysisGone, SimService
from ltl.storage import InvalidName, NameExists


# limity rozmiaru: dane z giełd i plików są niezaufane, a analiza trzyma wyniki w pamięci serwera
MAX_BODY = 25 * 1024 * 1024
MAX_ORDERS = 20000
MAX_TEXT = 8_000_000
MAX_FILE_B64 = 14_000_000           # ok. 10 MB pliku


async def limit_body(request: Request) -> None:
    n = request.headers.get("content-length", "")
    if n.isdigit() and int(n) > MAX_BODY:
        raise HTTPException(413, {"code": "too_large", "message": "Żądanie jest za duże (limit 25 MB)."})


class SettingsBody(BaseModel):
    format: str | None = None
    values: dict = {}
    rules: list[dict] | None = Field(None, max_length=200)


class FormatBody(BaseModel):
    name: str
    from_format: str | None = None


class FileIn(BaseModel):
    name: str = Field(max_length=300)
    data: str = Field(max_length=MAX_FILE_B64)                      # base64


class SourceIn(BaseModel):
    name: str = Field(max_length=300)
    text: str = Field(max_length=MAX_TEXT)


class ParseBody(BaseModel):
    format: str | None = None
    text: str = Field("", max_length=MAX_TEXT)
    files: list[FileIn] = Field([], max_length=10)
    drop_no_price: bool = False
    keep_history: bool = True
    current: list[dict] | None = Field(None, max_length=MAX_ORDERS)
    sources: list[SourceIn] = Field([], max_length=20)


class AnalyzeBody(BaseModel):
    format: str | None = None
    orders: list[dict] = Field(max_length=MAX_ORDERS)
    online: bool = True
    removed: list[str] = Field([], max_length=MAX_ORDERS)
    prefer: list[str] = Field([], max_length=MAX_ORDERS)       # numery zleceń ze statusem „Sprawdzone” / „Fix”: wygrywają przy duplikacie
    progress_id: str | None = Field(None, max_length=64)       # identyfikator z przeglądarki: pod nim odpytuje się postęp (``GET /api/sim/progress/{id}``)
    fresh: bool = False                                        # policz od nowa, nawet gdy serwer pamięta wynik dla tych samych danych (ponowne ustalanie położenia kodów)


class SearchBody(BaseModel):
    analysis_id: str
    progress_id: str | None = Field(None, max_length=64)
    format: str | None = None
    origin: dict | None = None
    start_at: str | None = None
    banned: list[str] = Field([], max_length=1000)
    points: list[dict] = Field([], max_length=100)
    owned: list[dict] = Field([], max_length=100)                      # zlecenia posiadane (obowiązkowe)
    fixed: list[str] = Field([], max_length=1000)                      # przypięte zlecenia (obowiązkowe po „Ponów obliczenia”)
    manual: list[dict] = Field([], max_length=200)                     # ręcznie zmienione warianty {"kind", "ids"}
    end: dict | None = None                                            # miejsce powrotu {"country", "postal"} (trasa powrotna)


class DetailBody(BaseModel):
    kind: str = Field(pattern="^(ltl|ftl)$")
    key: str = Field(max_length=4000)
    vias: list[dict] = Field([], max_length=60)
    event: dict | None = None
    recalc: bool = False


class EditVariantBody(BaseModel):
    kind: str = Field(pattern="^(ltl|ftl)$")
    key: str = Field(max_length=4000)
    ids: list[str] = Field(max_length=100)


class StopRef(BaseModel):
    kind: str = Field(pattern="^[SLUWR]$")
    order_id: str = Field(max_length=64)


class ReorderBody(BaseModel):
    kind: str = Field(pattern="^(ltl|ftl)$")
    key: str = Field(max_length=4000)
    stops: list[StopRef] = Field(max_length=200)           # przystanki wariantu w nowej kolejności


class PostalBody(BaseModel):
    country: str = Field(max_length=2)
    postal: str = Field(max_length=20)
    city: str = Field("", max_length=100)
    online: bool = True


class RankingSaveBody(BaseModel):
    analysis_id: str
    kind: str = Field(pattern="^(ltl|ftl)$")
    keys: list[str] = Field(max_length=1000)
    name: str = Field(max_length=200)
    overwrite: bool = False
    firm: bool = False


class WorkspaceBody(BaseModel):
    format: str | None = None
    data: dict


class TableBody(BaseModel):
    name: str = Field(max_length=200)
    orders: list[dict] = Field(max_length=MAX_ORDERS)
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
    limit: int = Field(3000, ge=1, le=20000)


class HistoryChanges(BaseModel):
    changes: list[dict] = Field(max_length=2000)


class GeoBody(BaseModel):
    codes: list[dict] = Field(max_length=200)


def make_router(auth, get_store) -> APIRouter:
    """``auth``: zależność zwracająca konto (albo None w trybie otwartym); ``get_store``: funkcja zwracająca bazę."""
    router = APIRouter(prefix="/api/sim", dependencies=[Depends(auth), Depends(limit_body)])
    cache: dict = {}
    lock = threading.Lock()

    def sim() -> SimService:
        store = get_store()
        with lock:
            if cache.get("store") is not store:                      # nowa baza (testy) = nowa usługa i nowe analizy
                cache["store"], cache["svc"] = store, SimService(store, os.environ.get("VALHALLA_URL"))
            return cache["svc"]

    def fmt_of(fmt: str | None, user: dict | None) -> str | None:
        return fmt or (user["format_name"] if user else None)

    def is_admin(user: dict | None) -> bool:
        return user is None or user.get("role") == "admin"

    def own_fmt(fmt: str | None, user: dict | None) -> str | None:
        """Stan roboczy (wczytane oferty) jest osobisty: zwykłe konto pracuje zawsze na własnym formacie, bez względu na ``fmt``."""
        return user["format_name"] if user is not None and user.get("role") != "admin" else fmt_of(fmt, user)

    def gone(e: AnalysisGone):
        raise HTTPException(410, {"code": "gone", "message": "Analiza wygasła - wczytaj dane od nowa."})

    @router.get("/settings")
    def get_settings(fmt: str | None = None, user: dict | None = Depends(auth)):
        return sim().settings_state(fmt_of(fmt, user), is_admin(user))


    @router.get("/fx")
    def get_fx():
        """Skąd są kursy walut, kiedy je ostatnio pobrano z NBP i kiedy będzie następna aktualizacja."""
        return nbp.status(get_store())

    @router.post("/fx/refresh")
    def refresh_fx():
        """„Pobierz teraz”: odświeża kursy z NBP od ręki (tylko przy włączonej aktualizacji; nie częściej niż co 30 s)."""
        if not nbp.status(get_store())["auto"]:
            raise HTTPException(409, {"code": "fx", "message": "Włącz „Kursy walut z NBP”, żeby pobrać je teraz - przy kursach ręcznych nic się nie zmienia samo."})
        return nbp.refresh(get_store(), force=True)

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
        if user is not None and user.get("role") != "admin" and any(u["format_name"] == name for u in Accounts(get_store()).list_users()):
            raise HTTPException(403, {"code": "format", "message": "Ten format należy do konta innego użytkownika - usunąć go może administrator."})
        sim().delete_format(name)
        return {"ok": True}

    @router.get("/example")
    def example():
        return {"text": sim().example()}


    @router.post("/parse")
    def parse(b: ParseBody, user: dict | None = Depends(auth)):
        return fast_json(sim().parse(fmt_of(b.format, user), b.text, [f.model_dump() for f in b.files], b.drop_no_price, b.keep_history, b.current,
                                     [x.model_dump() for x in b.sources]))


    @router.get("/progress/{pid}")
    def progress(pid: str):
        """Postęp długich obliczeń: ``{"phase": "geo" | "routes", "done", "total"}`` (pusty, gdy nic się nie liczy pod tym identyfikatorem)."""
        return sim().progress(pid)

    @router.post("/analyze")
    def analyze(b: AnalyzeBody, user: dict | None = Depends(auth)):
        return fast_json(sim().analyze(fmt_of(b.format, user), b.orders, b.online, b.removed, b.progress_id, b.fresh, b.prefer))


    @router.post("/search")
    def search(b: SearchBody, user: dict | None = Depends(auth)):
        try:
            return fast_json(sim().search(b.analysis_id, fmt_of(b.format, user), b.origin, b.start_at, b.banned, b.points,
                                          owned=b.owned, fixed=b.fixed, manual=b.manual, end=b.end, progress_id=b.progress_id))
        except AnalysisGone as e:
            gone(e)

    @router.post("/analysis/{aid}/detail")
    def variant_detail(aid: str, b: DetailBody):
        try:
            return fast_json(sim().variant_detail(aid, b.kind, b.key, b.vias, b.event, b.recalc))
        except AnalysisGone as e:
            gone(e)
        except ValueError as e:
            raise HTTPException(400, {"code": "route", "message": str(e)})

    @router.post("/analysis/{aid}/variant")
    def edit_variant(aid: str, b: EditVariantBody):
        try:
            return fast_json(sim().edit_variant(aid, b.kind, b.key, b.ids))
        except AnalysisGone as e:
            gone(e)

    @router.post("/analysis/{aid}/variant/order")
    def reorder_variant(aid: str, b: ReorderBody):
        """Ręczna kolejność przystanków wariantu (przeciąganie w „Przebiegu krok po kroku”)."""
        try:
            return fast_json(sim().reorder_variant(aid, b.kind, b.key, [{"kind": x.kind, "order_id": x.order_id} for x in b.stops]))
        except AnalysisGone as e:
            gone(e)

    @router.post("/geo/check")
    def check_postal(b: PostalBody):
        return fast_json(sim().check_postal(b.country, b.postal, b.city, b.online))

    @router.get("/geo/status")
    def postal_status(online: bool = True):
        return fast_json(sim().postal_status(online))

    @router.get("/rankings")
    def rankings():
        return {"rankings": sim().list_rankings()}

    @router.post("/rankings")
    def save_ranking(b: RankingSaveBody):
        try:
            name = sim().save_ranking(b.analysis_id, b.kind, b.keys, b.name, b.overwrite, b.firm)
        except AnalysisGone as e:
            gone(e)
        except NameExists:
            raise HTTPException(409, {"code": "exists", "message": f"Ranking „{b.name.strip()}” już istnieje - zaznacz „Nadpisz” albo zmień nazwę."})
        except InvalidName as e:
            raise HTTPException(400, {"code": "name", "message": str(e)})
        return {"name": name, "rankings": sim().list_rankings()}

    @router.get("/rankings/{name}")
    def load_ranking(name: str):
        try:
            return fast_json(sim().load_ranking(name))
        except KeyError:
            raise HTTPException(404, {"code": "missing", "message": f"Nie znaleziono rankingu „{name}”."})

    @router.delete("/rankings/{name}")
    def delete_ranking(name: str):
        return {"deleted": sim().delete_ranking(name), "rankings": sim().list_rankings()}

    @router.get("/analysis/{aid}/map")
    def variant_map(aid: str, kind: str, key: str):
        try:
            return fast_json(sim().variant_map(aid, kind, key))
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
        return sim().get_workspace(own_fmt(fmt, user))

    @router.put("/workspace")
    def put_workspace(b: WorkspaceBody, user: dict | None = Depends(auth)):
        return {"rev": sim().save_workspace(own_fmt(b.format, user), b.data)}

    @router.delete("/workspace")
    def delete_workspace(fmt: str | None = None, user: dict | None = Depends(auth)):
        sim().clear_workspace(own_fmt(fmt, user))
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
