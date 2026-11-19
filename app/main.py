"""ShopEase HTTP application."""
from contextlib import asynccontextmanager
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app.config import PROJECT_ROOT, get_settings
from app.db import open_database
from app.logging_config import configure_logging
from app.routers.health import router as health_router
from app.routers.support import router as support_router
from app.services.observability import RequestControls
from app.services import qa_scenarios as qa

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("shopease")

ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "provider_error",
    503: "index_not_ready",
}


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.settings = settings
    application.state.database = open_database(settings.resolved_database_path)
    application.state.controls = RequestControls(settings.rate_limit_per_minute)
    try:
        yield
    finally:
        application.state.database.dispose()


app = FastAPI(
    title="ShopEase Support Assistant",
    version=settings.app_version,
    description="Grounded policy support with persistent conversations and feedback.",
    lifespan=lifespan,
)
app.include_router(health_router)
app.include_router(support_router)
app.mount("/static", StaticFiles(directory=PROJECT_ROOT / "static"), name="static")


@app.get("/", include_in_schema=False)
def chat_page() -> FileResponse:
    return FileResponse(
        PROJECT_ROOT / "static" / "index.html",
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": qa.page_policy(
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            ),
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


@app.get("/ui-config", include_in_schema=False)
def ui_config() -> dict[str, bool]:
    return qa.browser_options()


def error_response(status_code: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": ERROR_CODES.get(status_code, "http_error"), "message": message}},
        headers=headers,
    )


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "The request could not be completed."
    return error_response(exc.status_code, message, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    return error_response(422, "Request validation failed.")


@app.middleware("http")
async def request_metadata(request: Request, call_next: RequestResponseEndpoint) -> Response:
    request_id = uuid4().hex
    request.state.request_id = request_id
    started = perf_counter()
    try:
        ip = request.client.host if request.client else "unknown"
        retry_after = 0 if qa.enabled("no_rate_limit") else request.app.state.controls.admit(ip)
        if retry_after:
            response = error_response(
                429, "Rate limit exceeded.", {"Retry-After": str(retry_after)}
            )
        else:
            response = await call_next(request)
    except Exception:
        logger.error("request_failed", extra={"request_id": request_id})
        response = error_response(500, "An internal error occurred.")
    elapsed = (perf_counter() - started) * 1000
    request.app.state.controls.record(
        response.status_code, elapsed, getattr(request.state, "refused", False)
    )
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request_completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "status_code": response.status_code,
            "latency_ms": round(elapsed, 2),
        },
    )
    return response
