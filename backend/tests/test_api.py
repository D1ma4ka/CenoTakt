from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base, database
from app.main import app
from app.services.demo import seed


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, date.today())

    def override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[database] = override
    yield TestClient(app, base_url="http://testserver/api/v1/")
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
    assert client.get("overview").json()["products"] == old["products"]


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
