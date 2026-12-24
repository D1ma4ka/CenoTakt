import os
import secrets
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.auth import attempts
from app.core.database import Base, database
from app.main import app
from app.models.tables import Shop, State
from app.modules.pricing.engine import Plan


@pytest.fixture()
def shops(tmp_path, monkeypatch):
    attempts.clear()
    key = secrets.token_urlsafe()
    monkeypatch.setenv("CENOTAKT_DEMO_REGISTRATION", "1")
    monkeypatch.setenv("CENOTAKT_DEMO_KEY", key)
    engine = create_engine(f"sqlite:///{tmp_path / 'shops.sqlite'}")

    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Shop(id=1, slug="demo", name="Демо", address="Пример"))
        db.add(State(id=1, plan=Plan().model_dump(mode="json")))
        db.commit()

    def override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[database] = override
    yield key, engine
    app.dependency_overrides.clear()
    engine.dispose()
    attempts.clear()


def visitor():
    return TestClient(app, base_url="http://testserver/api/v1/")


def account(key):
    return {
        "store_name": "Пример",
        "address": "Тест",
        "login": secrets.token_hex(8),
        "password": secrets.token_urlsafe(),
        "registration_key": key,
    }


def register(key):
    c = visitor()
    r = c.post("auth/register", json=account(key))
    assert r.status_code == 201
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


def test_access(shops, monkeypatch):
    key, _ = shops
    data = account(key)
    c = visitor()
    for path in ["overview", "products", "products/1", "auth/me", "store/report"]:
        assert c.get(path).status_code == 401
    for path in ["scan", "simulate", "scenarios", "reset", "auth/logout"]:
        assert c.post(path, json={}).status_code == 401
    with monkeypatch.context() as m:
        m.setenv("CENOTAKT_DEMO_REGISTRATION", "0")
        assert c.post("auth/register", json=data).status_code == 403
    for change in (
        {"registration_key": ""},
        {"password": ""},
        {"registration_key": "x"},
    ):
        r = c.post("auth/register", json=data | change)
        assert r.status_code in {403, 422}
        assert key not in r.text and data["password"] not in r.text
    r = c.post("auth/register", json=data)
    assert r.status_code == 201 and "HttpOnly" in r.headers["set-cookie"]
    assert c.post("auth/register", json=data).status_code == 409
    assert c.get("auth/me").json() == r.json()
    assert c.post("auth/logout").status_code == 403
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert (
        c.post(
            "auth/logout", headers={"Origin": "https://external.invalid"}
        ).status_code
        == 403
    )
    assert c.post("reset?confirm=RESET_DEMO").status_code == 403
    assert c.post("auth/logout").status_code == 204
    assert c.get("auth/me").status_code == 401
    assert c.post(
        "auth/login", json={k: data[k] for k in ("login", "password")}
    ).is_success


def test_isolation(shops):
    key, _ = shops
    a, b = register(key), register(key)
    today = date.today().isoformat()
    item = {
        "name": "Сыр",
        "category": "Сыры",
        "producer": "Луг",
        "gtin": "00000000000017",
        "batches": [
            {
                "made": today,
                "expires": today,
                "quantity": 3,
                "base": "100.01",
                "cost": "60",
            }
        ],
    }
    product = a.post("products", json=item).json()
    path = "products/" + str(product["id"])
    assert b.get(path).status_code == 404
    assert b.put(path, json=item).status_code == 404
    assert b.delete(path).status_code == 404
    assert b.get("overview").json()["counts"]["units"] == 0
    assert b.post("products", json=item).status_code == 201
    assert a.put("pricing/mode", json={"pricing_mode": "rules"}).is_success
    assert b.get("overview").json()["pricing_mode"] == "auto"
    assert b.get("store/report").json() is None
    code = "(01)00000000000017(21)Test"
    assert a.post(
        "scan", json={"code": code, "batch_id": product["batches"][0]["id"]}
    ).is_success
    assert b.post("scan", json={"code": code}).json()["batch_id"] is None
    public = visitor()
    assert public.get("customer").json()["offers"] == []
    assert public.get("customer?store=bad").status_code == 404
    slug = a.get("auth/me").json()["store"]["slug"]
    row = public.get("customer?store=" + slug).json()["offers"][0]
    assert set(row) == {
        "name",
        "pack",
        "category",
        "gtin",
        "id",
        "expires",
        "days",
        "offer",
        "reason",
    }
    assert set(row["offer"]) == {"price", "saving", "base", "percent", "bonus"}
    assert (
        public.post(
            "customer/scan", json={"store": slug, "code": code, "batch_id": 2}
        ).status_code
        == 422
    )


def test_migration(tmp_path):
    path = tmp_path / "old.sqlite"

    def upgrade(target):
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", target],
            env=dict(os.environ, DATABASE_URL=f"sqlite:///{path}"),
            cwd=Path(__file__).resolve().parents[1],
            check=True,
        )

    upgrade("cee566d5d479")
    with sqlite3.connect(path) as con:
        con.execute(
            "INSERT INTO products(id,name,producer,category,gtin) VALUES (9,'Свой','Луг','Сыр','00000000000017')"
        )
        con.execute(
            "INSERT INTO batches VALUES(8,9,'2025-01-01','2025-01-02',7000,3000,42)"
        )
        con.execute("INSERT INTO links VALUES('00000000000017:A',8)")
        con.execute("INSERT INTO settings VALUES(1,'{}',1)")
        con.execute("INSERT INTO history VALUES('2025-01-01',1,2,3,4,5,6)")
        con.execute("INSERT INTO scenarios VALUES(1,'Свой','{}')")
        con.execute(
            "INSERT INTO movements VALUES(1,'2025-01-01','sale',8,'lot','00000000000017',1,7000,250,3000,'{}')"
        )
    upgrade("head")
    with sqlite3.connect(path) as con:
        assert not con.execute("pragma foreign_key_check").fetchall()
        assert con.execute("SELECT pricing_mode FROM settings").fetchone() == ("rules",)
        assert con.execute(
            "SELECT quantity FROM batches JOIN links ON id=batch_id"
        ).fetchone() == (42,)
        for table in ("products", "links", "history", "movements", "scenarios"):
            assert con.execute(f"SELECT store_id FROM {table}").fetchall() == [(1,)]


def test_expiry_and_limit(shops):
    from app.models.tables import Access

    key, engine = shops
    client = register(key)
    with Session(engine) as db:
        db.query(Access).update({"expires": 0})
        db.commit()
    assert client.get("auth/me").status_code == 401
    for _ in range(20):
        r = client.post(
            "auth/login", json={"login": "missing", "password": secrets.token_urlsafe()}
        )
    assert r.status_code == 429


def preview(c, path):
    r = c.post("imports/preview", files={"file": (path.name, path.read_bytes())})
    assert r.is_success
    return r.json()


def accept(c, ticket):
    return c.post("imports/confirm", json={"preview_id": ticket["preview_id"]})


def test_delivery(shops, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from app.receiving.examples import make

    key, _ = shops
    make(tmp_path, date.today())
    c = register(key)
    other = register(key)
    for bad in ["bad-date.pdf", "bad-count.xlsx"]:
        failed = preview(c, tmp_path / bad)
        assert not failed["can_commit"]
        assert not accept(c, failed).is_success
    ticket = preview(c, tmp_path / "delivery.xlsx")
    assert ticket["can_commit"]
    assert c.get("products").json() == []
    assert accept(other, ticket).status_code == 404
    with ThreadPoolExecutor(2) as workers:
        outcomes = list(workers.map(lambda _: accept(c, ticket).json(), range(2)))
    assert sorted(x["replayed"] for x in outcomes) == [False, True]
    assert outcomes[0]["import_id"] == outcomes[1]["import_id"]
    assert outcomes[0]["created_batches"] == 2 and outcomes[0]["added_units"] == 3
    for path in ["delivery.pdf", "delivery.xlsx"]:
        dup = preview(c, tmp_path / path)
        assert all(r["status"] == "duplicate" for r in dup["rows"])
        assert accept(c, dup).json()["duplicates"] == 3
    view = c.get("overview").json()
    assert view["counts"]["units"] == 3
    assert view["counts"]["skus"] == 1 and view["counts"]["batches"] == 2
    p = view["products"][0]
    assert c.get(f"products/{p['id']}").json() == p
    public = visitor()
    slug = c.get("auth/me").json()["store"]["slug"]
    code = "(01)00000000000017(21)DEMO-A"
    found = public.post("customer/scan", json={"store": slug, "code": code}).json()
    assert found["batch_id"] == p["batches"][0]["id"]
    offers = public.get("customer?store=" + slug).json()["offers"]
    for row, b in zip(offers, p["batches"], strict=True):
        assert row["offer"]["base"] == b["base"] == "100.00"
        for attr in ("price", "saving"):
            assert row["offer"][attr] == b["offer"][attr] == b["recommendation"][attr]
    assert other.get("products").json() == []
    assert not preview(other, tmp_path / "delivery.xlsx")["can_commit"]
    stale = preview(c, tmp_path / "next.pdf")
    assert c.put("pricing/mode", json={"pricing_mode": "rules"}).is_success
    assert accept(c, stale).status_code == 409
    assert accept(c, preview(c, tmp_path / "next.pdf")).json()["added_units"] == 1


def test_receipt_limits(shops, tmp_path):
    from openpyxl import load_workbook

    from app.models.tables import Receipt
    from app.receiving.examples import make

    key, engine = shops
    data = account(key)
    c = visitor()
    c.headers["X-CSRF-Token"] = c.post("auth/register", json=data).json()["csrf_token"]
    make(tmp_path, date.today())
    path = tmp_path / "delivery.xlsx"
    book = load_workbook(path)
    sheet = book.active
    sheet.append([cell.value for cell in sheet[2]])
    book.save(path)
    ticket = preview(c, path)
    assert ticket["rows"][1]["status"] == "duplicate"
    other = visitor()
    other.headers["X-CSRF-Token"] = other.post("auth/login", json=data).json()[
        "csrf_token"
    ]
    assert accept(other, ticket).status_code == 404
    with Session(engine) as db:
        db.get(Receipt, ticket["preview_id"]).expires = 0
        db.commit()
    assert accept(c, ticket).status_code == 409
    sheet["B3"] = "WRONG"
    book.save(path)
    bad = preview(c, path)
    assert not bad["can_commit"] and not accept(c, bad).is_success
    assert c.get("products").json() == []
    assert (
        c.post("imports/preview", files={"file": ("a.pdf", b"x" * 5300000)}).status_code
        == 413
    )
    assert (
        c.post("imports/preview", files={"file": ("a.exe", b"data")}).status_code == 415
    )


def test_reset_only_demo(shops, tmp_path):
    from app.demo_admin import set_password
    from app.receiving.examples import make

    key, engine = shops
    client = register(key)
    make(tmp_path, date.today())
    ticket = preview(client, tmp_path / "delivery.xlsx")
    assert accept(client, ticket).is_success
    stock = client.get("products").json()
    password = secrets.token_urlsafe()
    with Session(engine) as db:
        set_password(db, password)
    demo = visitor()
    demo.headers["X-CSRF-Token"] = demo.post(
        "auth/login", json={"login": "demo", "password": password}
    ).json()["csrf_token"]
    assert demo.post("reset?confirm=RESET_DEMO").is_success
    assert client.get("products").json() == stock
    assert accept(client, ticket).json()["replayed"]
    assert client.get("store/report").json() is None
    assert not client.get("overview").json()["scenarios"]
    assert demo.get("store/report").json()["series"]


def test_auto_cap_and_checkout_price_are_store_scoped(shops):
    key, _ = shops
    a, b = register(key), register(key)
    today = date.today().isoformat()
    item = {
        "name": "Батон",
        "category": "Хлеб",
        "producer": "Пекарня",
        "gtin": "00000000000017",
        "batches": [
            {
                "made": today,
                "expires": today,
                "quantity": 50,
                "base": "100.00",
                "cost": "60.00",
            }
        ],
    }
    public = visitor()

    def offer(client):
        slug = client.get("auth/me").json()["store"]["slug"]
        return public.get("customer?store=" + slug).json()["offers"][0]["offer"]

    for client in (a, b):
        assert client.post("products", json=item).status_code == 201
    original = offer(a)
    assert original["base"] == "100.00" and original["saving"] != "0.00"
    assert offer(b) == original

    # В auto сохраняются общие границы плана, хотя сами правила не действуют.
    assert a.put("pricing", json={"cap": 0}).is_success
    state = a.get("overview").json()
    assert state["pricing_mode"] == "auto"
    lot = state["products"][0]["batches"][0]
    updated = offer(a)
    assert updated["price"] == updated["base"] == lot["base"] == original["base"]
    assert updated["saving"] == lot["offer"]["saving"] == "0.00"
    assert offer(b) == original
