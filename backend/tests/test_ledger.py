from datetime import date, timedelta
from decimal import Decimal as D

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.tables import Movement
from app.modules.analytics.ledger import aggregate, report
from app.modules.inventory.status import annotate
from app.services.demo import seed


def row(kind, qty, cost=5000, benefit=2000):
    return Movement(kind=kind, quantity=qty, cost=cost, base=10000, cashback=benefit)


def test_reversals_and_comparison():
    metrics = aggregate(
        [
            row("sale", 10),
            row("sale", 30, benefit=0),
            row("cancel", 2),
            row("return", 1),
            row("writeoff", 2),
        ]
    )
    assert metrics["gross"] == 700 and metrics["cashback"] == 140
    assert metrics["net"] == 560 and metrics["increment"] == 140
    assert metrics["recorded"] == 100 and metrics["baseline"] == 170
    assert metrics["difference"] == 70 and metrics["percent"] == D("41.18")


def test_insufficient_evidence():
    empty = aggregate([])
    assert empty["percent"] is None
    incomplete = aggregate([row("writeoff", 3, None), row("sale", 20)])
    assert (
        incomplete["missing_cost"]
        and incomplete["baseline"] is None
        and incomplete["recorded"] is None
    )
    assert incomplete["difference"] is None and incomplete["percent"] is None
    assert aggregate([row("sale", 1, None)])["baseline"] is None


def test_missing_days_and_frozen_terms():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    today = date(2026, 12, 15)
    with Session(engine) as db:
        assert report(db, 30, "week", today) is None
        seed(db, today)
        sale = db.scalar(select(Movement).where(Movement.kind == "sale"))
        assert sale.terms["plan"]["rules"][0]["model"] == "step"
        assert sale.terms["price"] == sale.base - sale.cashback
        assert sale.terms["versions"] == {"step": "1.0"}
        for kind in ("closed", "observed"):
            db.delete(
                db.scalar(
                    select(Movement).where(
                        Movement.kind == kind, Movement.day == today - timedelta(days=1)
                    )
                )
            )
        db.flush()
        assert report(db, 30, "week", today) is None
        b = {
            "id": 1,
            "made": today - timedelta(days=7),
            "offer": True,
            "days": 8,
            "quantity": 20,
        }
        annotate(db, [{"batches": [b]}], today)
        assert b["risk"] is None and b["sold"] is None and not b["reasons"]
