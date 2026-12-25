"""Локальный замер API через TestClient на новой SQLite, без сетевых портов."""

import argparse
import json
import os
import secrets
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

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


def paired_load(cabinet, guest, reference):
    """Два независимых клиента, шесть одновременных пар чтений."""
    samples = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for _ in range(6):
            start = perf_counter_ns()
            private = pool.submit(cabinet.get, "overview")
            public = pool.submit(guest.get, "customer")
            a, b = private.result(), public.result()
            samples.append(round((perf_counter_ns() - start) / 1_000_000, 2))
            a.raise_for_status()
            b.raise_for_status()
            if a.json() != reference[0] or b.json() != reference[1]:
                raise ValueError("Разные ответы при одновременном чтении каталога")
    return {"pair_ms": samples, "median_pair_ms": median(samples)}


def audit(db_path, paired=False):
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
            guest = TestClient(app, base_url="http://testserver/api/v1/")
            storefront, customer = measure(guest, engine, "customer")
            result = {
                "source": "P3 synthetic demo, FastAPI TestClient",
                "catalog": profile(cabinet, storefront, RESPONSE),
                "overview": overview,
                "customer": customer,
            }
            if paired:
                result["source"] = "Synthetic demo, TestClient, local hour 13"
                result["paired"] = paired_load(client, guest, (cabinet, storefront))
                result["coverage"] = Counter(
                    "mlp" if b["forecast"] else "pace" if b["risk_forecast"] else "none"
                    for p in cabinet["products"]
                    for b in p["batches"]
                )
            return result
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paired", action="store_true", help="Параллельное чтение в 13 ч."
    )
    paired = parser.parse_args().paired
    with TemporaryDirectory() as folder:
        path = Path(folder) / "audit.sqlite"
        if paired:
            # Импорт app при patch должен видеть тот же изолированный URL.
            os.environ["DATABASE_URL"] = f"sqlite:///{path}"
            with patch("app.services.demand.local_hour", return_value=13):
                result = audit(path, paired=True)
        else:
            result = audit(path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
