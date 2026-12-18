"""Szybka odpowiedź JSON dla danych, które usługi już zamieniły na typy JSON (``ws_service.jsonable``, odpowiedzi Symulatora).

Domyślnie FastAPI przepuszcza wynik funkcji przez ``jsonable_encoder`` (rekurencyjne przejście po całej strukturze), co przy arkuszach floty
i analizie ofert (setki KB) kosztuje kilka razy więcej niż sam zapis JSON. Tu dane trafiają od razu do ``JSONResponse``; gdy trafi się typ spoza
JSON (numpy, data), wracamy do zwykłej drogi FastAPI - wynik jest wtedy taki sam jak bez skrótu."""
from __future__ import annotations

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def fast_json(data, status_code: int = 200) -> JSONResponse:
    try:
        return JSONResponse(data, status_code=status_code)
    except TypeError:
        return JSONResponse(jsonable_encoder(data), status_code=status_code)
