from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.api.responses import failure
from app.core.config import settings
from app.core.database import init_db
from app.services.hindsight_service import HindsightServiceError


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(api_router, prefix="/api")

if settings.app_env.casefold() in {"development", "dev", "local"}:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(
    _: Request, error: StarletteHTTPException
) -> JSONResponse:
    message = (
        error.detail
        if isinstance(error.detail, str)
        else "The request could not be completed."
    )
    return JSONResponse(
        status_code=error.status_code,
        content=failure(f"HTTP_{error.status_code}", message),
        headers=error.headers,
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    _: Request, error: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=failure("VALIDATION_ERROR", "Request validation failed."),
    )


@app.exception_handler(HindsightServiceError)
async def handle_hindsight_error(
    _: Request, error: HindsightServiceError
) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content=failure("HINDSIGHT_UNAVAILABLE", str(error)),
    )


@app.exception_handler(SQLAlchemyError)
async def handle_database_error(
    _: Request, error: SQLAlchemyError
) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=failure("DATABASE_ERROR", "A database operation failed."),
    )
