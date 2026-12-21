from datetime import date
from decimal import Decimal as D

from app.modules.inventory.status import status
from app.modules.pricing.engine import money, quote


def render(product, plan, today: date):
    batches = []
    for b in product.batches:
        days = (b.expires - today).days
        base = money(D(b.base) / 100)
        result = quote(base, days, plan) if days >= 0 and b.quantity else None
        batches.append(
            {
                "id": b.id,
                "made": b.made,
                "expires": b.expires,
                "days": days,
                "quantity": b.quantity,
                "cost": money(D(b.cost) / 100),
                "base": base,
                "status": status(days, b.quantity),
                "offer": result,
                "percent": money(result.saving * 100 / base) if result else None,
                "bonus": money(base * D(".02")) if result else None,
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
