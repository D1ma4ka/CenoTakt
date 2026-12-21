"""Административная сессия привязана к одному магазину."""

import hashlib
import os
import secrets
from collections import defaultdict, deque
from threading import Lock
from time import time
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.database import database
from app.models.tables import Access, Shop, State
from app.modules.pricing.engine import Plan

RawDB = Annotated[Session, Depends(database)]
router = APIRouter(prefix="/api/v1/auth")
hasher = PasswordHasher()
COOKIE = "ct_access"
TTL = 28800
attempts = defaultdict(deque)
lock = Lock()


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Registration(Login):
    store_name: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=256)
    registration_key: str = Field(min_length=1, max_length=256)


def throttle(request):
    host = request.client.host if request.client else "local"
    now = time()
    with lock:
        q = attempts[host]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= 20:
            raise HTTPException(429, "Слишком много попыток. Повторите через минуту")
        q.append(now)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def admin(db: RawDB, request: Request):
    writing = request.method not in {"GET", "HEAD"}
    if writing and db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    session = db.get(Access, digest(request.cookies.get(COOKIE, "")))
    if not session or session.expires <= time():
        raise HTTPException(401, "Войдите в кабинет")
    if writing and not secrets.compare_digest(
        session.csrf.encode(), request.headers.get("X-CSRF-Token", "").encode()
    ):
        raise HTTPException(403, "Нужно обновить сессию")
    db.info.update(store=session.store_id, access=session)
    return db


DB = Annotated[Session, Depends(admin)]


def identity(shop, access):
    return {
        "store": {
            "id": shop.id,
            "name": shop.name,
            "address": shop.address,
            "slug": shop.slug,
        },
        "login": shop.login,
        "csrf_token": access.csrf,
    }


def begin(db, shop, response):
    token = secrets.token_urlsafe(32)
    session = Access(
        digest=digest(token),
        store_id=shop.id,
        csrf=secrets.token_urlsafe(32),
        expires=int(time()) + TTL,
    )
    db.add(session)
    result = identity(shop, session)
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=TTL,
        httponly=True,
        secure=os.getenv("CENOTAKT_SECURE_COOKIE") == "1",
        samesite="strict",
    )
    return result


@router.post("/register", status_code=201)
def register(data: Registration, request: Request, response: Response, db: RawDB):
    throttle(request)
    configured = os.getenv("CENOTAKT_DEMO_KEY", "")
    if (
        os.getenv("CENOTAKT_DEMO_REGISTRATION") != "1"
        or not configured
        or not secrets.compare_digest(
            configured.encode(), data.registration_key.encode()
        )
    ):
        raise HTTPException(403, "Регистрация недоступна с этим приглашением")
    login = data.login.strip().casefold()
    if (
        not login
        or login == "demo"
        or not data.store_name.strip()
        or not data.address.strip()
        or len(data.password.strip()) < 8
    ):
        raise HTTPException(
            422,
            "Заполните данные магазина. Пароль от 8 символов, логин demo зарезервирован",
        )
    if db.scalar(select(Shop.id).where(Shop.login == login)):
        raise HTTPException(409, "Этот логин недоступен")
    shop = Shop(
        name=data.store_name.strip(),
        address=data.address.strip(),
        login=login,
        password_hash=hasher.hash(data.password),
        slug="s-" + secrets.token_hex(10),
    )
    db.add(shop)
    db.flush()
    db.add(
        State(
            id=shop.id,
            plan=Plan().model_dump(mode="json"),
            pricing_mode="auto",
            ledger_ready=True,
        )
    )
    return begin(db, shop, response)


@router.post("/login")
def login(data: Login, request: Request, response: Response, db: RawDB):
    throttle(request)
    shop = db.scalar(select(Shop).where(Shop.login == data.login.strip().casefold()))
    if shop and shop.password_hash:
        try:
            hasher.verify(shop.password_hash, data.password)
        except VerificationError:
            pass
        else:
            return begin(db, shop, response)
    raise HTTPException(401, "Проверьте логин и пароль")


@router.get("/me")
def me(db: DB):
    return identity(db.get(Shop, db.info["store"]), db.info["access"])


@router.post("/logout", status_code=204)
def logout(response: Response, db: DB):
    db.delete(db.info["access"])
    db.commit()
    response.delete_cookie(COOKIE)
