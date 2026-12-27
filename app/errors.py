"""One error shape for the whole API: {"error": {"code", "message", "details"}}."""
import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("tomato")


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        self.status, self.code, self.message, self.details = status, code, message, details


def _response(status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": details}}, status)


def install(app: FastAPI) -> None:
    @app.exception_handler(APIError)
    async def api_error(_: Request, e: APIError):
        return _response(e.status, e.code, e.message, e.details)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        details = [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()]
        return _response(422, "VALIDATION_ERROR", "Invalid request", jsonable_encoder(details))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException):
        return _response(e.status_code, "HTTP_ERROR", str(e.detail))

    @app.exception_handler(Exception)
    async def crash(_: Request, e: Exception):
        log.exception("unhandled error")
        return _response(500, "INTERNAL_ERROR", "Unexpected server error")
