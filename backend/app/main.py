import os
import re
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import router as auth_router
from app.api.demand import router as demand_router
from app.api.imports import router as import_router
from app.api.integrations import router as integrations_router
from app.api.routes import router
from app.core.database import engine, root
from app.models.tables import History, Log, Movement, Product, Receipt, Saved, State
from app.services.demo import seed


@asynccontextmanager
async def startup(app):
    with Session(engine) as db:
        if not db.get(State, 1):
            if any(
                db.scalar(select(table.store_id).where(table.store_id == 1).limit(1))
                for table in (Product, History, Log, Saved, Movement, Receipt)
            ):
                raise RuntimeError(
                    "Есть данные без настроек. Сначала восстановите настройки из копии"
                )
            seed(db, date.today(), expanded=True)

    yield


app = FastAPI(
    title="CenoTakt", version="0.1.0", lifespan=startup, docs_url=None, redoc_url=None
)
app.mount(
    "/swagger",
    StaticFiles(
        directory=root / "frontend/node_modules/swagger-ui-dist", check_dir=False
    ),
)


@app.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="CenoTakt API",
        swagger_js_url="/swagger/swagger-ui-bundle.js",
        swagger_css_url="/swagger/swagger-ui.css",
        swagger_favicon_url="/swagger/favicon-32x32.png",
        swagger_ui_parameters={"validatorUrl": None},
    )


app.include_router(router)
app.include_router(auth_router)
app.include_router(import_router)
app.include_router(demand_router)
app.include_router(integrations_router)


@app.middleware("http")
async def local(request: Request, call_next):
    if request.url.path.endswith("/imports/preview"):
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > 5 * 1024 * 1024 + 65536:
            return JSONResponse({"detail": "Проверьте размер файла"}, 413)
    origin = request.headers.get("origin")
    allowed = {
        f"http://{host}:{port}"
        for host in ("localhost", "127.0.0.1")
        for port in (5173, 8000)
    }
    test_origin = os.getenv("CENOTAKT_UI_URL", "")
    if os.getenv("CENOTAKT_TEST") == "1" and re.fullmatch(
        r"http://127[.]0[.]0[.]1:[0-9]{1,5}", test_origin
    ):
        allowed.add(test_origin)
    if origin and origin not in allowed:
        return JSONResponse({"detail": "Недопустимый источник"}, 403)
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "Недопустимый источник"}, 403)
    result = await call_next(request)
    result.headers["Cache-Control"] = "no-store"
    return result


@app.exception_handler(IntegrityError)
async def conflict(request, error):
    return JSONResponse(
        {"detail": "Конфликт данных. Проверьте уникальность GTIN и кода."}, 409
    )


@app.exception_handler(RequestValidationError)
async def invalid(request, error):
    if request.url.path.startswith("/api/v1/auth"):
        return JSONResponse({"detail": "Проверьте поля формы"}, 422)
    problem = error.errors()[0]
    message = str(
        problem.get("ctx", {}).get("error")
        or "Проверьте обязательные поля, даты, диапазоны и точность сумм (до копеек)"
    )
    return JSONResponse({"detail": message}, 422)


@app.exception_handler(ValueError)
async def bad(request, error):
    return JSONResponse({"detail": str(error)}, 422)


@app.get("/", summary="Информация о локальном API")
def index():
    return {
        "name": app.title,
        "version": app.version,
        "overview": "/api/v1/overview",
        "docs": "/docs",
    }
