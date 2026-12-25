from datetime import date
from decimal import Decimal as D

from app.modules.inventory.status import OBSERVATION_DAYS, status
from app.modules.pricing.engine import Quote, money, quote
from app.modules.pricing.risk import Evidence, assess


def render(
    product, plan, today: date, mode, data, linked, advise=None, *, with_forecast=True
):
    coverage, sales = data
    evidence = {}
    for b in product.batches:
        base = money(D(b.base) / 100)
        seen = sum(day >= b.made for day in coverage[b.id])
        sold = sales[b.id] if seen == OBSERVATION_DAYS and sales[b.id] >= 0 else None
        conflict = bool(linked.get(b.id, set()) - {b.expires})
        evidence[b.id] = Evidence(
            base,
            money(D(b.cost) / 100),
            b.made,
            b.expires,
            today,
            product.category,
            b.quantity,
            sold,
            seen,
            plan.floor,
            plan.ceiling,
            plan.cap,
            conflict,
        )
    recommendations, reason = (
        advise(product, evidence)
        if advise
        else ({}, "Нет сопоставимых данных об акциях")
    )
    batches = []
    for b in product.batches:
        days = (b.expires - today).days
        x = evidence[b.id]
        base, seen, sold = x.base, x.observed, x.sold
        risk_forecast = None
        if b.id in recommendations:
            rec, parameters, forecast = recommendations[b.id]
        else:
            rec, risk_forecast = assess(x, with_forecast=with_forecast)
            parameters = {
                "fallback_reason": reason if rec.price is not None else rec.reasons[0]
            }
            forecast = None
        result = None
        if rec.price is not None:
            result = (
                quote(base, days, plan)
                if mode == "rules"
                else Quote(
                    price=rec.price,
                    saving=rec.saving,
                    explanation=" · ".join(rec.reasons),
                )
            )

        batches.append(
            {
                "id": b.id,
                "lot": b.lot,
                "expiry_source": b.source,
                "recommendation": rec,
                "forecast": forecast,
                "risk_forecast": risk_forecast,
                "calculation": {
                    "date": today,
                    "observed": seen,
                    "source": "movements" if sold is not None else "fallback",
                    "mode": mode,
                    "cap": str(plan.cap),
                    "floor": str(plan.floor),
                    "ceiling": str(plan.ceiling),
                    **parameters,
                },
                "made": b.made,
                "expires": b.expires,
                "days": days,
                "quantity": b.quantity,
                "cost": money(D(b.cost) / 100),
                "base": base,
                "status": status(days, b.quantity),
                "offer": result,
                "percent": money(result.saving * 100 / base) if result else None,
                "bonus": money(D(0)) if result else None,
            }
        )
    return {
        "id": product.id,
        "name": product.name,
        "producer": product.producer,
        "pack": product.pack,
        "category": product.category,
        "gtin": product.gtin,
        "batches": batches,
    }
