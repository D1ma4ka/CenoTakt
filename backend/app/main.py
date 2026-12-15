from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes import router
from app.core.database import engine
from app.models.tables import State
from app.services.demo import seed


@asynccontextmanager
async def startup(app):
    with Session(engine) as db:
        if not db.get(State, 1):
            seed(db, date.today())
    yield


app = FastAPI(title="CenoTakt", version="0.1.0", lifespan=startup)
app.include_router(router)


@app.middleware("http")
async def local(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin not in {
        f"http://{host}:{port}"
        for host in ("localhost", "127.0.0.1")
        for port in (5173, 8000)
    }:
        return JSONResponse({"detail": "Недопустимый источник"}, 403)
    return await call_next(request)


@app.exception_handler(IntegrityError)
async def conflict(request, error):
    return JSONResponse(
        {"detail": "Конфликт данных. Проверьте уникальность GTIN и кода."}, 409
    )


@app.exception_handler(RequestValidationError)
async def invalid(request, error):
    problem = error.errors()[0]
    message = str(
        problem.get("ctx", {}).get("error")
        or "Проверьте обязательные поля, даты, диапазоны и точность сумм (до копеек)"
    )
    return JSONResponse({"detail": message}, 422)


@app.exception_handler(ValueError)
async def bad(request, error):
    return JSONResponse({"detail": str(error)}, 422)
