"""Une demande à laquelle il manque une donnée, ou dont une valeur est mal écrite : la réponse, en français.

FastAPI répond d'office par la liste de ce qui cloche, en anglais et pour un programmeur
(``[{"type": "missing", "loc": ["query", "temps_s"], …}]``) ; elle s'affichait telle quelle dans la page.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MESSAGE = "Il manque une information, ou une valeur n'est pas valable."


def answer_plainly(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def refused(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": MESSAGE}, status_code=422)
