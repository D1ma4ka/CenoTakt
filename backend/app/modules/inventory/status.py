"""Демонстрационные настройки предупреждений, не участвующие в цене."""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_CEILING
from decimal import Decimal as D

from sqlalchemy import select

from app.models.tables import Movement

SOON_DAYS = 3
OBSERVATION_DAYS = 3


def status(days: int, quantity: int) -> str:
    if days < 0:
        return "Просрочено"
    if not quantity:
        return "Нет в наличии"
    return "Истекает" if days <= SOON_DAYS else "В наличии"


def observations(db, today, batch_ids=None):
    start = today - timedelta(days=OBSERVATION_DAYS)
    coverage = defaultdict(set)
    sales = defaultdict(int)
    query = select(
        Movement.batch_id, Movement.day, Movement.kind, Movement.quantity
    ).where(
        Movement.store_id == db.info.get("store", 1),
        Movement.batch_id.is_not(None),
        Movement.day >= start,
        Movement.day < today,
        Movement.kind.in_(("observed", "sale", "cancel")),
    )
    if batch_ids is not None:
        query = query.where(Movement.batch_id.in_(batch_ids))
    for batch_id, day, kind, quantity in db.execute(query):
        if kind == "observed":
            coverage[batch_id].add(day)
        elif kind == "sale":
            sales[batch_id] += quantity
        else:
            sales[batch_id] -= quantity
    return coverage, sales


def annotate(db, items, today, evidence=None):
    start = today - timedelta(days=OBSERVATION_DAYS)
    coverage, sales = evidence or observations(db, today)
    for p in items:
        for b in p["batches"]:
            key = b["id"]
            valid = (
                len(coverage[key]) == OBSERVATION_DAYS
                and b["made"] <= start
                and sales[key] >= 0
            )
            sold = sales[key] if valid else None
            reason = []
            risk = None
            if b["offer"]:
                if b["days"] <= SOON_DAYS:
                    reason.append("Скоро истекает срок")
                if valid:
                    remaining = (
                        D(b["quantity"]) - D(sold) * (b["days"] + 1) / OBSERVATION_DAYS
                    )
                    risk = max(
                        0, int(remaining.to_integral_value(rounding=ROUND_CEILING))
                    )
                    if sold == 0:
                        reason.append(f"Нет продаж за {OBSERVATION_DAYS} дн.")
                    elif risk:
                        reason.append(f"При текущем темпе останется {risk} шт.")
            b.update(sold=sold, reasons=reason, risk=risk)
    return items
