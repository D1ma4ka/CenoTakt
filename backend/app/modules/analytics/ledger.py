"""Денежные обороты из журнала, независимо от текущей формулы и склада."""

from datetime import timedelta
from decimal import Decimal as D

from sqlalchemy import func, select

from app.models.tables import Movement
from app.modules.pricing.engine import money

# Параметры только для демосценария. Влияют на отчёт, не на предложение.
INCREMENTAL_PERCENT = 20
STORE_PERCENT = 100


def aggregate(rows):
    gross = cashback = loss = extra_cost = 0
    known_loss = known_cost = True
    for row in rows:
        if row.kind == "writeoff":
            if row.cost is None:
                known_loss = False
            else:
                loss += row.cost * row.quantity
        elif row.kind in ("sale", "return", "cancel") and row.cashback > 0:
            units = row.quantity if row.kind == "sale" else -row.quantity
            gross += row.base * units
            cashback += row.cashback * units
            if row.cost is None:
                known_cost = False
            else:
                extra_cost += row.cost * units
    turnover = D(gross) / 100
    benefit = D(cashback) / 100
    recorded = D(loss) / 100 if known_loss else None
    # Для отрицательного нетто (возвраты из предыдущего периода) оценка не строится.
    comparable = gross >= 0 and extra_cost >= 0
    delta = (
        money(D(extra_cost) * INCREMENTAL_PERCENT / 10000)
        if known_loss and known_cost and comparable
        else None
    )
    baseline = recorded + delta if delta is not None else None
    return {
        "gross": turnover,
        "cashback": benefit,
        "net": money(turnover - benefit * STORE_PERCENT / 100),
        "increment": money(turnover * INCREMENTAL_PERCENT / 100)
        if gross >= 0
        else None,
        "recorded": recorded,
        "baseline": baseline,
        "difference": delta,
        "percent": money(delta * 100 / baseline) if baseline else None,
        "missing_cost": not (known_cost and known_loss),
    }


def report(db, days, group, today):
    tenant = Movement.store_id == db.info.get("store", 1)
    end = db.scalar(select(func.max(Movement.day)).where(tenant, Movement.day < today))
    if not end:
        return None
    start = end - timedelta(days=days - 1)
    rows = list(
        db.scalars(
            select(Movement)
            .where(
                tenant, Movement.day.between(start, end), Movement.kind != "observed"
            )
            .order_by(Movement.day, Movement.id)
        )
    )
    if len({r.day for r in rows if r.kind == "closed"}) != days:
        return None
    periods = {}
    for row in rows:
        key = (
            row.day - timedelta(days=row.day.weekday())
            if group == "week"
            else row.day.replace(day=1)
        )
        periods.setdefault(key, []).append(row)
    series = [
        {"start": values[0].day, "end": values[-1].day, **aggregate(values)}
        for values in periods.values()
    ]
    return {
        "start": start,
        "end": end,
        "store_share": STORE_PERCENT,
        "uplift": INCREMENTAL_PERCENT,
        "series": series,
        **aggregate(rows),
    }
