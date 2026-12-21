from datetime import date, timedelta
from time import perf_counter

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.api.routes import overview, storefront
from app.core.database import Base
from app.models.tables import Movement
from app.services.assortment import extend
from app.services.demo import seed


def test_full_catalog(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'demo.sqlite'}")
    Base.metadata.create_all(engine)
    today = date.today()
    with Session(engine) as db:
        seed(db, today, expanded=True)
        assert extend(db, today) == 0
        calls = []

        @event.listens_for(engine, "before_cursor_execute")
        def count(*args):
            calls.append(1)

        start = perf_counter()
        data = overview(db)
        print(
            "Обзор до JSON", round(perf_counter() - start, 3), "с, запросов", len(calls)
        )
        assert len(calls) < 20
        assert data["pricing_mode"] == "auto"
        assert data["counts"]["skus"] == 540
        assert (
            len({(p["name"], p["producer"], p["pack"]) for p in data["products"]})
            == 540
        )
        assert (
            data["counts"]["expired_batches"] > 0
            and data["counts"]["expiring_batches"] > 0
        )
        batches = [b for p in data["products"] for b in p["batches"]]
        for b in batches:
            if b["offer"]:
                assert b["offer"].price == b["recommendation"].price
        assert any(not b["quantity"] for b in batches)
        assert any(b["sold"] == 0 for b in batches)
        assert any(b["sold"] is None for b in batches)
        first, second = data["products"][60]["batches"]
        assert first["offer"].saving > second["offer"].saving
        assert storefront(db)["example"].endswith("SHOW01")
        original = first["sold"]
        sale = db.scalar(
            select(Movement).where(
                Movement.batch_id == first["id"], Movement.kind == "sale"
            )
        )
        for day, kind in [
            (today, "sale"),
            (today + timedelta(days=1), "sale"),
            (sale.day, "cancel"),
        ]:
            db.add(
                Movement(
                    store_id=1,
                    batch_id=sale.batch_id,
                    lot=sale.lot,
                    gtin=sale.gtin,
                    day=day,
                    kind=kind,
                    quantity=1,
                    base=sale.base,
                    cost=sale.cost,
                    cashback=0,
                    terms={},
                )
            )
        assert overview(db)["products"][60]["batches"][0]["sold"] == original - 1
    engine.dispose()
