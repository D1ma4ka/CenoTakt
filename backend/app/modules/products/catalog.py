from datetime import date
from decimal import Decimal as D

from app.modules.inventory.status import OBSERVATION_DAYS, status
from app.modules.pricing.engine import Quote, money, quote
from app.modules.pricing.risk import Evidence, recommend


def render(product, plan, today: date, mode, data, linked):
    coverage, sales = data
    batches = []
    for b in product.batches:
        days = (b.expires - today).days
        base = money(D(b.base) / 100)
        seen = sum(day >= b.made for day in coverage[b.id])
        sold = sales[b.id] if seen == OBSERVATION_DAYS and sales[b.id] >= 0 else None
        conflict = bool(linked.get(b.id, set()) - {b.expires})
        rec = recommend(
            Evidence(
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
        )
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
                "calculation": {
                    "date": today,
                    "observed": seen,
                    "source": "movements" if sold is not None else "fallback",
                    "mode": mode,
                    "cap": str(plan.cap),
                    "floor": str(plan.floor),
                    "ceiling": str(plan.ceiling),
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
