import secrets
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base, database
from app.demo_admin import set_password
from app.main import app
from app.services.demo import seed


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, date.today())
        password = secrets.token_urlsafe()
        set_password(db, password)

    def override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[database] = override
    c = TestClient(app, base_url="http://testserver/api/v1/")
    login = c.post("auth/login", json={"login": "demo", "password": password})
    c.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    yield c
    app.dependency_overrides.clear()
    engine.dispose()


def test_catalog(client):
    state = client.get("overview").json()
    assert len(state["products"]) == 60 and state["metrics"]["batches"] == 119
    assert len(state["history"]) == 30
    batch = {
        "base": 100,
        "cost": 50,
        "quantity": 2,
        "made": "2025-01-01",
        "expires": "2025-02-01",
    }
    item = {
        "name": "Сыр",
        "producer": "Луг",
        "gtin": "00000000000017",
        "category": "Сыры",
        "batches": [batch],
    }
    created = client.post("products", json=item)
    assert created.status_code == 201
    url = f"products/{created.json()['id']}"
    assert client.post("products", json=item).status_code == 409
    assert client.get(url).json()["batches"][0]["offer"] is None
    item["name"] = "Обновлён"
    assert client.put(url, json=item).json()["name"] == item["name"]
    batch["expires"] = "2024-01-01"
    assert client.put(url, json=item).status_code == 422
    assert client.delete(url).is_success
    assert client.get(url).status_code == 404


def test_engine(client):
    old = client.get("overview").json()
    x = old["scenarios"][0]["experiment"]
    assert client.post("simulate", json=x).is_success
    assert client.get("products").json() == old["products"]
    assert client.put("pricing", json={"floor": 1000}).status_code == 422
    assert client.get("overview").json()["plan"] == old["plan"]
    assert client.put("pricing", json=x["plan"]).is_success
    assert client.post("scenarios", json={"name": "Тест", "experiment": x}).is_success
    assert len(client.get("overview").json()["scenarios"]) == 3
    assert client.post("reset").status_code == 422
    assert client.post("reset?confirm=RESET_DEMO").is_success
    assert client.get("overview").json()["pricing_mode"] == "auto"
    assert client.put("pricing/mode", json={"pricing_mode": "rules"}).is_success
    assert client.get("overview").json()["products"][:60] == old["products"]


def test_mark(client):
    code = "(01)02000000000015(21)DEMO"
    for bad in ["12", code + "(17)251332", code.replace("15", "16")]:
        assert client.post("scan", json={"code": bad}).status_code == 422
    assert client.post("scan", json={"code": code, "batch_id": 3}).status_code == 422
    assert client.post("scan", json={"code": code, "batch_id": 1}).is_success
    assert client.post("scan", json={"code": code}).json()["batch_id"] == 1


def test_root(client):
    response = client.get("http://testserver/")
    assert response.status_code == 200
    assert response.json()["overview"] == "/api/v1/overview"


def test_store_and_customer(client):
    # Запрос покупателя первым, без действий сотрудника.
    storefront = client.get("customer").json()
    a, b = storefront["offers"][:2]
    assert a["pack"] == "1 л" and a["days"] == 0 and a["expires"] != b["expires"]
    assert a["offer"]["price"] == "90.94" and b["offer"]["price"] == "155.90"
    assert "cost" not in a and "quantity" not in a and "plan" not in storefront
    assert (
        client.post("scan", json={"code": storefront["example"]}).json()["batch_id"]
        == a["id"]
    )
    inventory = client.get("overview").json()["products"]
    first, second = inventory[0]["batches"]
    assert first["quantity"] != second["quantity"] and first["sold"] == 0
    assert "Нет продаж" in " ".join(first["reasons"])
    assert second["sold"] is None and not second["reasons"]
    assert first["offer"]["price"] == a["offer"]["price"]
    expired = next(o for o in storefront["offers"] if o["days"] < 0)
    assert not expired["offer"] and "истёк" in expired["reason"]


def test_update_expiry_stock_and_plan(client):
    from datetime import timedelta

    product = client.get("products/1").json()
    payload = {k: product[k] for k in ("name", "gtin", "category", "producer", "pack")}
    payload["batches"] = [
        {k: b[k] for k in ("id", "made", "expires", "quantity", "base", "cost")}
        for b in product["batches"]
    ]
    payload["batches"][0]["quantity"] = 0
    future = (date.today() + timedelta(days=1)).isoformat()
    payload["batches"][1]["expires"] = future
    assert client.put("products/1", json=payload).is_success
    a, b = client.get("customer").json()["offers"][:2]
    assert a["offer"] is None and a["reason"] == "Нет в наличии"
    assert b["expires"] == future and b["offer"]["percent"] == 35
    assert client.put(
        "pricing", json={"rules": [{"model": "percent", "params": {"rate": 10}}]}
    ).is_success
    assert client.get("customer").json()["offers"][1]["offer"]["percent"] == 10
    assert client.get("overview").json()["products"][0]["batches"][1]["percent"] == 10


@pytest.mark.parametrize("days", [30, 90, 180])
def test_periods_and_history(client, days):
    from datetime import timedelta
    from decimal import Decimal as D

    path = f"store/report?days={days}"
    weekly = client.get(path + "&group=week").json()
    monthly = client.get(path + "&group=month").json()
    for r in (weekly, monthly):
        cursor = date.fromisoformat(r["start"])
        assert (date.fromisoformat(r["end"]) - cursor).days + 1 == days
        for period in r["series"]:
            assert date.fromisoformat(period["start"]) == cursor
            cursor = date.fromisoformat(period["end"]) + timedelta(days=1)
        assert cursor == date.fromisoformat(r["end"]) + timedelta(days=1)
        for key in ("gross", "cashback", "net", "recorded"):
            assert sum(D(str(p[key])) for p in r["series"]) == D(str(weekly[key]))
        assert D(str(r["baseline"])) - D(str(r["recorded"])) == D(str(r["difference"]))
    assert client.put("pricing", json={"cap": 0}).is_success
    assert client.delete("products/1").is_success
    assert client.get(path).json() == weekly


def test_conflicting_expiry_is_not_a_match(client):
    code = client.get("customer").json()["example"]
    response = client.post("scan", json={"code": code + "(17)010101"}).json()
    assert response["conflict"] and response["batch_id"] is None
