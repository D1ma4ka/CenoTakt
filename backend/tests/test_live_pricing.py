"""Сквозные проверки учёта продаж, автоматического расчёта и резервного пути."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal as D
from shutil import copytree

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.api.auth import attempts
from app.core.database import Base, database
from app.main import app
from app.models.tables import DemandSignal, Movement, Shop, State
from app.modules.pricing import adaptive, release
from app.modules.pricing.engine import Plan
from app.services import demand


@pytest.fixture
def store(tmp_path, monkeypatch):
    attempts.clear()
    key = secrets.token_urlsafe()
    monkeypatch.setenv("CENOTAKT_DEMO_REGISTRATION", "1")
    monkeypatch.setenv("CENOTAKT_DEMO_KEY", key)
    monkeypatch.delenv("CENOTAKT_MODEL_RELEASE", raising=False)
    monkeypatch.delenv("CENOTAKT_INTRADAY_POLICY", raising=False)
    monkeypatch.setattr(demand, "local_hour", lambda: 13)
    engine = create_engine(f"sqlite:///{tmp_path / 'store.sqlite'}")

    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Shop(id=1, slug="demo", name="Демо", address="Пример"))
        db.add(State(id=1, plan=Plan().model_dump(mode="json")))
        db.commit()

    def override():
        with Session(engine) as session:
            yield session

    def visitor():
        return TestClient(app, base_url="http://testserver/api/v1/")

    def create_account():
        client = visitor()
        result = client.post(
            "auth/register",
            json={
                "store_name": "Пример",
                "address": "Тест",
                "login": secrets.token_hex(8),
                "password": secrets.token_urlsafe(),
                "registration_key": key,
            },
        )
        assert result.status_code == 201
        client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
        return client

    app.dependency_overrides[database] = override
    try:
        yield create_account(), engine, create_account, visitor
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        attempts.clear()


def create(client, ends=(0,), category="Молочные продукты"):
    today = date.today()
    item = {
        "name": "Молоко",
        "category": category,
        "producer": "Тест",
        "gtin": "00000000000017",
        "batches": [
            {
                "made": (today - timedelta(days=3)).isoformat(),
                "expires": (today + timedelta(days=n)).isoformat(),
                "quantity": 12,
                "base": "119.90",
                "cost": "80.00",
            }
            for n in ends
        ],
    }
    res = client.post("products", json=item)
    assert res.status_code == 201
    return f"products/{res.json()['id']}"


def panel():
    today = date.today()
    return {
        "day": today.isoformat(),
        "history_through": (today - timedelta(days=1)).isoformat(),
        "store_days": 224,
        "sales_0": [420, 355, 630],
        "sales_30": [780, 650, 1100],
        "sales_50": [1200, 900, 1650],
        "visitors_before": 400,
        "visitors_reference": 400,
        "track_from_open": True,
    }


def purchase(b):
    return {
        "event_id": "receipt-1",
        "batch_id": b["id"],
        "quantity": 10,
        "base": b["base"],
        "cashback": b["offer"]["saving"],
    }


@pytest.mark.parametrize("policy", ["intraday-1", "intraday-2"])
def test_sale_reprices_future_only(store, monkeypatch, policy):
    if policy == "intraday-1":
        monkeypatch.setenv("CENOTAKT_INTRADAY_POLICY", policy)
    c, engine, _, visitor = store
    path = create(c)
    old = c.get(path).json()["batches"][0]
    assert old["recommendation"]["model"] == "risk-1.0" and old["forecast"] is None
    b = c.put(path + "/demand", json=panel()).json()["batches"][0]
    assert b["recommendation"]["model"] == release.current().version
    assert b["calculation"]["policy"] == policy
    assert b["calculation"]["sales_today"] == 0 and b["calculation"]["feedback"] < 1
    assert D(b["offer"]["saving"]) > 0
    assert 0 < D(b["forecast"]["sales"]) <= 12
    data = purchase(b)
    assert c.post(path + "/sales", json=data | {"base": "119.89"}).status_code == 409
    assert c.post(path + "/sales", json=data | {"cashback": 0}).status_code == 409
    assert c.post(path + "/sales", json=data | {"quantity": 13}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: c.post(path + "/sales", json=data), range(2)))
    assert sorted(r.json()["replayed"] for r in results) == [False, True]
    assert c.post(path + "/sales", json=data | {"quantity": 1}).status_code == 409
    new = c.get(path).json()["batches"][0]
    assert new["quantity"] == 2 and new["calculation"]["sales_today"] == 10
    assert new["calculation"]["feedback"] > b["calculation"]["feedback"]
    assert D(new["offer"]["saving"]) < D(b["offer"]["saving"])
    assert new == c.get("overview").json()["products"][0]["batches"][0]
    slug = c.get("auth/me").json()["store"]["slug"]
    public = visitor().get("customer?store=" + slug).json()["offers"][0]
    assert public["offer"]["base"] == new["base"] == old["base"] == "119.90"
    assert public["offer"]["saving"] == new["offer"]["saving"]
    assert not set(public).intersection(
        {"forecast", "quantity", "recommendation", "calculation", "cost"}
    )
    with Session(engine) as db:
        row = db.scalars(select(Movement)).one()
        assert row.quantity == 10 and row.cashback == int(100 * D(data["cashback"]))
        assert (
            row.terms["model"] == release.current().version
            and row.terms["policy"] == policy
        )
        assert row.terms["price"] + row.cashback == row.base
    final = purchase(new) | {"quantity": 2, "event_id": "receipt-2"}
    assert c.post(path + "/sales", json=final).is_success
    assert c.get(path).json()["batches"][0]["offer"] is None


def test_restricted_inputs_and_store_boundary(store):
    c, _, new_account, visitor = store
    path = create(c)
    other = new_account()
    second = create(other)
    original = other.get(second).json()
    assert visitor().put(path + "/demand", json=panel()).status_code == 401
    assert (
        c.put(path + "/demand", json=panel(), headers={"X-CSRF-Token": ""}).status_code
        == 403
    )
    assert other.put(path + "/demand", json=panel()).status_code == 404
    assert other.delete(path + "/demand").status_code == 404
    for change in (
        {"visitors_before": 0},
        {"sales_0": [0, 0, 0]},
        {"sales_50": [-1, 2, 3]},
        {"store_days": 223},
        {"day": (date.today() + timedelta(days=1)).isoformat()},
        {"history_through": date.today().isoformat()},
        {"sales_30": [1, 2]},
    ):
        assert c.put(path + "/demand", json=panel() | change).status_code == 422
    b = c.put(path + "/demand", json=panel()).json()["batches"][0]
    assert other.post(path + "/sales", json=purchase(b)).status_code == 404
    assert other.post(second + "/sales", json=purchase(b)).status_code == 404
    assert other.get(second).json() == original
    assert c.delete(path + "/demand").is_success
    assert c.get(path).json()["batches"][0]["recommendation"]["model"] == "risk-1.0"


def test_restricted_plan_manual_and_two_batches(store, monkeypatch):
    c, _, _, _ = store
    path = create(c, (3, 0))
    assert c.put(path + "/demand", json=panel()).is_success
    assert c.put("pricing", json={"cap": "12.50", "floor": "110.00"}).is_success
    rows = c.get(path).json()["batches"]
    assert all(r["recommendation"]["model"] == release.current().version for r in rows)
    assert rows[0]["days"] == 3 and rows[1]["days"] == 0
    for b in rows:
        assert D(b["offer"]["price"]) >= 110 and D(b["percent"]) <= D("12.50")
        assert D(b["offer"]["price"]) + D(b["offer"]["saving"]) == D(b["base"])
    assert c.put("pricing", json={"cap": 0}).is_success
    control = c.get(path).json()["batches"]
    assert all(D(b["offer"]["saving"]) == 0 for b in control)
    for row, plain in zip(rows, control, strict=True):
        assert row["forecast"]["without_cashback"] == {
            k: plain["forecast"][k] for k in ("sales", "profit")
        }
    assert c.put("pricing/mode", json={"pricing_mode": "rules"}).is_success
    assert c.put(
        "pricing", json={"rules": [{"model": "percent", "params": {"rate": 7}}]}
    ).is_success
    for b in c.get(path).json()["batches"]:
        assert b["offer"]["saving"] == "8.39" and b["forecast"]
    monkeypatch.setenv("CENOTAKT_MODEL_RELEASE", "off")
    for b in c.get(path).json()["batches"]:
        assert b["offer"]["saving"] == "8.39" and b["forecast"] is None


def test_stale_data_corrupt_weights_and_clock(store, monkeypatch, tmp_path):
    c, engine, _, _ = store
    path = create(c)
    data = panel() | {"track_from_open": False}
    b = c.put(path + "/demand", json=data).json()["batches"][0]
    assert (
        b["calculation"]["feedback"] is None and b["calculation"]["sales_today"] is None
    )
    monkeypatch.setattr(demand, "local_hour", lambda: 20)
    later = c.get(path).json()["batches"][0]
    assert D(later["forecast"]["sales"]) < D(b["forecast"]["sales"])
    folder = copytree(release.DEFAULT, tmp_path / "copy")
    monkeypatch.setenv("CENOTAKT_MODEL_RELEASE", str(folder))
    assert release.current()
    (folder / "mlp.npz").write_bytes(b"broken")
    backup = c.get(path).json()["batches"][0]
    assert (
        backup["forecast"] is None and backup["recommendation"]["model"] == "risk-1.0"
    )
    (folder / "mlp.npz").unlink()
    assert c.get(path).is_success
    monkeypatch.delenv("CENOTAKT_MODEL_RELEASE")
    with Session(engine) as db:
        row = db.scalars(select(DemandSignal)).one()
        row.payload = data | {
            "day": (date.today() - timedelta(days=1)).isoformat(),
            "history_through": (date.today() - timedelta(days=2)).isoformat(),
        }
        db.commit()
    assert (
        "свежие" in c.get(path).json()["batches"][0]["calculation"]["fallback_reason"]
    )


@pytest.mark.parametrize(
    "ends,category",
    [((-1,), "Хлеб"), ((0,), "Прочее"), ((7,), "Хлеб"), ((1, 2, 3), "Хлеб")],
)
def test_unavailable_or_outside_model_domain(store, ends, category):
    c, _, _, _ = store
    path = create(c, ends, category)
    batch = c.put(path + "/demand", json=panel()).json()["batches"][0]
    assert batch["forecast"] is None and batch["recommendation"]["model"] == "risk-1.0"
    assert batch["calculation"]["fallback_reason"]
    if ends[0] == -1:
        assert batch["offer"] is None


def test_advice_changes_are_private_deduplicated_and_transactional(store):
    c, _, new_account, visitor = store
    path = create(c)
    b = c.get(path).json()["batches"][0]
    history = f"batches/{b['id']}/recommendations"
    assert visitor().get(history).status_code == 401
    assert new_account().get(history).status_code == 404
    first = c.get(history).json()
    assert len(first) == 1 and first[0]["recommendation"] == b["recommendation"]
    assert c.get("overview").is_success and c.get(history).json() == first
    assert c.put(path + "/demand", json=panel()).is_success
    assert c.put(path + "/demand", json=panel()).is_success
    assert c.put("pricing/mode", json={"pricing_mode": "rules"}).is_success
    latest = c.get(path).json()["batches"][0]
    rows = c.get(history).json()
    assert len(rows) == 3 and rows[-1] == first[0]
    assert rows[0]["mode"] == "rules" and rows[1]["mode"] == "auto"
    assert rows[0]["applied_saving"] == latest["offer"]["saving"]
    assert rows[0]["recommendation"] == latest["recommendation"]
    assert (
        c.post(path + "/sales", json=purchase(latest) | {"quantity": 99}).status_code
        == 409
    )
    assert c.get(history).json() == rows
    assert c.delete(path).is_success
    assert c.get(history).status_code == 404
    other = create(c)
    assert other
    assert len(c.get(history).json()) == 1


def test_retail_atomic_private_and_repeatable(store):
    c, _, new_account, visitor = store
    path = create(c)
    retail = "integrations/retail/demand"
    one = {"gtin": "00000000000017", "demand": panel()}
    payload = {"items": [one]}
    assert visitor().put(retail, json=payload).status_code == 401
    assert new_account().put(retail, json=payload).status_code == 404
    assert c.put(retail, json=payload, headers={"X-CSRF-Token": ""}).status_code == 403
    for invalid in (
        [],
        [one] * 101,
        [one, one],
        [one | {"phone": "123"}],
        [one | {"demand": panel() | {"store_id": 1}}],
    ):
        assert c.put(retail, json={"items": invalid}).status_code == 422
    two = one | {"gtin": "00000000000024"}
    pair = {"items": [one, two]}
    assert c.put(retail, json=pair).status_code == 404
    assert c.get(path).json()["batches"][0]["forecast"] is None
    other = c.get(path).json()
    body = {k: other[k] for k in ("name", "category", "producer")}
    body["gtin"] = two["gtin"]
    batch = other["batches"][0]
    body["batches"] = [
        {k: batch[k] for k in ("made", "expires", "base", "cost", "quantity")}
    ]
    assert c.post("products", json=body).is_success
    stale = panel() | {"day": (date.today() + timedelta(days=1)).isoformat()}
    assert (
        c.put(retail, json={"items": [one, two | {"demand": stale}]}).status_code == 422
    )
    assert c.get(path).json()["batches"][0]["forecast"] is None
    assert c.put(retail, json=pair).json() == {"received": 2, "updated": 2}
    assert c.put(retail, json=pair).json() == {"received": 2, "updated": 0}
    assert all(p["batches"][0]["forecast"] for p in c.get("products").json())


def test_loyalty_uses_actual_offer_and_saved_sale(store):
    c, _, new_account, visitor = store
    path = create(c)
    c.put(path + "/demand", json=panel()).raise_for_status()
    c.put("pricing/mode", json={"pricing_mode": "rules"}).raise_for_status()
    product = c.get(path).json()
    b = product["batches"][0]
    order = purchase(b)
    quote = "integrations/loyalty/quote"
    sale = "integrations/loyalty/sale"
    data = {"gtin": product["gtin"], "batch_id": b["id"], "quantity": order["quantity"]}
    ref = {"event_id": order["event_id"]}
    other = new_account()
    assert visitor().post(quote, json=data).status_code == 401
    assert other.post(quote, json=data).status_code == 404
    assert c.post(quote, json=data | {"quantity": 13}).status_code == 409
    assert c.post(quote, json=data | {"card": "123"}).status_code == 422
    assert c.post(sale, json=ref).status_code == 404
    assert c.post(quote, json=data, headers={"X-CSRF-Token": ""}).status_code == 403
    expected = {
        "kind": "quote",
        "currency": "RUB",
        "payout_enabled": False,
        "checkout_kopecks": 119900,
        "quantity": 10,
        "cashback_kopecks": int(D(b["offer"]["saving"]) * 1000),
        "net_kopecks": int(D(b["offer"]["price"]) * 1000),
    }
    assert c.post(quote, json=data).json() == expected
    assert c.get(path).json() == product
    assert c.post(path + "/sales", json=order).is_success
    assert c.put("pricing", json={"cap": 0}).is_success
    assert c.post(quote, json=data).status_code == 409
    assert other.post(sale, json=ref).status_code == 404
    assert c.post(sale, json=ref).json() == expected | {"kind": "recorded_sale"}
    assert c.get(path).json()["batches"][0]["quantity"] == 2


def test_comparison_sources_and_boundaries(store):
    c, _, _, visitor = store
    assert visitor().get("store/benchmarks").status_code == 401
    data = c.get("store/benchmarks").json()
    assert data["synthetic"] and data["discount_percent"] == 15
    groups = data["groups"]
    assert groups["all"]["offer_lots"] == 949
    assert groups["all"]["model_lots"] == 18584
    assert groups["all"]["models"]["mlp"]["hit_percent"] == "76.830"
    assert groups["all"]["offers"]["risk-2.0"]["profit"] == "-924230.425"
    for group in groups.values():
        assert len(group["models"]) == 6 and len(group["offers"]) == 3
        assert group["model_lots"] and group["offer_lots"]
        assert D(group["offers"]["fixed"]["cashback"]) == 0


def test_same_gtin_and_receipt_key_are_separate_for_two_stores(store):
    a, _, new_account, visitor = store
    b = new_account()
    first, second = create(a), create(b)
    body = {"items": [{"gtin": "00000000000017", "demand": panel()}]}
    for client in (a, b):
        assert client.put("integrations/retail/demand", json=body).is_success
    assert b.put("pricing", json={"cap": 0}).is_success
    left = a.get(first).json()["batches"][0]
    right = b.get(second).json()["batches"][0]
    assert D(left["offer"]["saving"]) > 0 and D(right["offer"]["saving"]) == 0
    history = f"batches/{right['id']}/recommendations"
    original = b.get(history).json()
    assert a.get(history).status_code == 404
    assert a.post(first + "/sales", json=purchase(left)).is_success
    assert b.get(second).json()["batches"][0] == right
    assert b.get(history).json() == original
    assert b.post(second + "/sales", json=purchase(right)).is_success
    ref = {"event_id": purchase(left)["event_id"]}
    endpoint = "integrations/loyalty/sale"
    assert visitor().post(endpoint, json=ref).status_code == 401
    assert (
        a.post(
            endpoint, json=ref, headers={"X-CSRF-Token": b.headers["X-CSRF-Token"]}
        ).status_code
        == 403
    )
    assert a.post(endpoint, json=ref).json()["cashback_kopecks"] > 0
    assert b.post(endpoint, json=ref).json()["cashback_kopecks"] == 0
    assert a.post("auth/logout").status_code == 204
    assert a.post(endpoint, json=ref).status_code == 401
    assert b.post(endpoint, json=ref).is_success


@pytest.mark.parametrize(
    "ends,hour,tracked",
    [
        ((0,), 8, True),
        ((0,), 13, False),
        ((1,), 17, True),
        ((0, 2), 17, True),
        ((0,), 22, True),
    ],
)
def test_uncovered_cases_retain_original_policy(
    store, monkeypatch, ends, hour, tracked
):
    client, _, _, _ = store
    monkeypatch.setattr(demand, "local_hour", lambda: hour)
    path = create(client, ends)
    payload = panel() | {"track_from_open": tracked}
    batches = client.put(path + "/demand", json=payload).json()["batches"]
    assert all(b["calculation"]["policy"] == "intraday-1" for b in batches)
    if not tracked:
        assert batches[0]["calculation"]["feedback"] is None


def test_bad_calibration_preserves_mlp_and_old_sales(store, monkeypatch, tmp_path):
    client, engine, _, _ = store
    path = create(client)
    first = client.put(path + "/demand", json=panel()).json()["batches"][0]
    assert first["calculation"]["policy"] == "intraday-2"
    assert client.post(path + "/sales", json=purchase(first)).is_success
    folder = tmp_path / "adaptive"
    copytree(adaptive.DEFAULT, folder)
    monkeypatch.setattr(adaptive, "DEFAULT", folder)
    for name in ("calibration.json", "validation.json"):
        file = folder / name
        original = file.read_bytes()
        file.write_bytes(original + b" ")
        batch = client.get(path).json()["batches"][0]
        assert batch["calculation"]["policy"] == "intraday-1"
        assert batch["recommendation"]["model"] == release.current().version
        file.write_bytes(original)
    monkeypatch.setenv("CENOTAKT_INTRADAY_POLICY", "intraday-1")
    assert client.get(path).json()["batches"][0] == batch
    assert client.post(path + "/sales", json=purchase(first)).json()["replayed"]
    with Session(engine) as db:
        row = db.scalars(select(Movement)).one()
        assert row.terms["policy"] == "intraday-2"
        assert row.cashback == int(100 * D(first["offer"]["saving"]))


def test_other_batch_sales_block_single_lot_adjustment(store):
    client, _, _, _ = store
    path = create(client, (0, 1))
    batches = client.put(path + "/demand", json=panel()).json()["batches"]
    later = max(batches, key=lambda x: x["expires"])
    payload = purchase(later) | {"quantity": later["quantity"]}
    assert client.post(path + "/sales", json=payload).is_success
    batch = next(b for b in client.get(path).json()["batches"] if b["quantity"])
    assert batch["days"] == 0 and batch["calculation"]["policy"] == "intraday-1"


def test_adaptive_evening_store_limits_and_rollback(store, monkeypatch):
    client, _, _, _ = store
    monkeypatch.setattr(demand, "local_hour", lambda: 17)
    path = create(client)
    client.put(path + "/demand", json=panel()).raise_for_status()
    client.put("pricing", json={"cap": "12.50", "floor": "110.00"}).raise_for_status()
    current = client.get(path).json()["batches"][0]
    assert current["calculation"]["policy"] == "intraday-2"
    assert D(current["offer"]["price"]) >= 110 and D(current["percent"]) <= D("12.50")
    assert D(current["offer"]["price"]) + D(current["offer"]["saving"]) == D(
        current["base"]
    )
    monkeypatch.setenv("CENOTAKT_INTRADAY_POLICY", "intraday-1")
    previous = client.get(path).json()["batches"][0]
    assert previous["calculation"]["policy"] == "intraday-1"
    assert previous["calculation"]["feedback"] != current["calculation"]["feedback"]
    monkeypatch.delenv("CENOTAKT_INTRADAY_POLICY")
    assert client.get(path).json()["batches"][0] == current
