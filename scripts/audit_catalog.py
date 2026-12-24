"""Локальный замер API через TestClient на новой SQLite, без сетевых портов."""

import json
import os
import secrets
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def measure(client, engine, path):
    calls = 0

    def count(*args):
        nonlocal calls
        calls += 1

    client.get(path).raise_for_status()  # прогрев
    samples = []
    event.listen(engine, "before_cursor_execute", count)
    try:
        for _ in range(5):
            calls = 0
            start = perf_counter_ns()
            response = client.get(path)
            elapsed = (perf_counter_ns() - start) / 1_000_000
            response.raise_for_status()
            samples.append(
                {"ms": round(elapsed, 2), "sql": calls, "bytes": len(response.content)}
            )
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return response.json(), {
        "median_ms": median(s["ms"] for s in samples),
        "samples": samples,
    }


def profile(overview, storefront, category_weights):
    lots = {
        b["id"]: (p["category"], b) for p in overview["products"] for b in p["batches"]
    }
    public = {b["id"]: b["offer"] for b in storefront["offers"]}
    if (
        public.keys() != lots.keys()
        or len(lots) != overview["counts"]["batches"]
        or len(public) != len(storefront["offers"])
    ):
        raise ValueError("Разные списки партий")
    categories, statuses = Counter(), Counter()
    zero_sales = with_cashback = 0
    for key, (category, batch) in lots.items():
        statuses[batch["recommendation"]["status"]] += 1
        offer = batch["offer"]
        if offer is None and public[key] is None:
            continue
        if not offer or not public[key]:
            raise ValueError(f"Расхождение доступности партии {key}")
        price, saving = Decimal(offer["price"]), Decimal(offer["saving"])
        if price + saving != Decimal(batch["base"]) or any(
            public[key][field] != value
            for field, value in (
                ("base", batch["base"]),
                ("price", offer["price"]),
                ("saving", offer["saving"]),
            )
        ):
            raise ValueError(f"Расхождение сумм партии {key}")
        categories[category] += 1
        zero_sales += batch["sold"] == 0
        with_cashback += saving > 0
    return {
        "date": overview["today"],
        "mode": overview["pricing_mode"],
        "counts": overview["counts"],
        "recommendations": statuses,
        "available_by_category": categories,
        "default_category_weight": sum(
            n for k, n in categories.items() if k not in category_weights
        ),
        "available_zero_sales": zero_sales,
        "with_cashback": with_cashback,
    }


def audit(db_path):
    # app.core.database создаёт engine при импорте. Изолируем его до загрузки app.
    if db_path.exists():
        raise FileExistsError(db_path)
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["CENOTAKT_SECURE_COOKIE"] = "0"
    from app.core.database import engine
    from app.demo_admin import set_password
    from app.main import app
    from app.modules.pricing.risk import RESPONSE

    if engine.url.database != str(db_path):
        raise RuntimeError("Ожидалась временная база")
    try:
        command.upgrade(Config(BACKEND / "alembic.ini"), "head")
        with TestClient(app, base_url="http://testserver/api/v1/") as client:
            password = secrets.token_urlsafe()
            with Session(engine) as db:
                set_password(db, password)
            client.post(
                "auth/login", json={"login": "demo", "password": password}
            ).raise_for_status()
            cabinet, overview = measure(client, engine, "overview")
            client.cookies.clear()
            storefront, customer = measure(client, engine, "customer")
            return {
                "source": "P3 synthetic demo, FastAPI TestClient",
                "catalog": profile(cabinet, storefront, RESPONSE),
                "overview": overview,
                "customer": customer,
            }
    finally:
        engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        result = audit(Path(folder) / "audit.sqlite")
    print(json.dumps(result, indent=2, ensure_ascii=False))
