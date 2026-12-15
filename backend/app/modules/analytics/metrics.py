from decimal import Decimal as D

from app.modules.pricing.engine import MODELS, Plan, Rule, money, quote


def active(items):
    return [b for p in items for b in p["batches"] if b["offer"]]


def totals(batches):
    n = len(batches) or 1
    return {
        "price": money(sum((b["offer"].price for b in batches), D(0)) / n),
        "base": money(sum((b["base"] for b in batches), D(0)) / n),
        "batches": len(batches),
        "expiring": sum(b["days"] <= 3 for b in batches),
        "savings": money(
            sum((b["offer"].saving * b["quantity"] for b in batches), D(0))
        ),
        "avoided": money(
            sum(
                (
                    b["cost"] * b["quantity"] * D(".2")
                    for b in batches
                    if b["days"] <= 3 and b["offer"].saving
                ),
                D(0),
            )
        ),
    }


def metrics(items):
    batches = active(items)

    def bins(values, cuts):
        counts = [0] * (len(cuts) + 1)
        for v in values:
            counts[sum(v > cut for cut in cuts)] += 1
        return counts

    discounts = [b["offer"].saving * 100 / b["base"] for b in batches]
    models = []
    for m in MODELS.values():
        plan = Plan(rules=[Rule(model=m.id)])
        savings = sum(
            (quote(b["base"], b["days"], plan).saving * b["quantity"] for b in batches),
            D(0),
        )
        models.append({"name": m.name, "value": money(savings)})
    return dict(
        **totals(batches),
        expiry=bins([b["days"] for b in batches], [1, 3, 7]),
        discounts=bins(discounts, [0, 10, 20, 30]),
        models=models,
        dynamic=sum(
            any(b["offer"] and b["offer"].saving for b in p["batches"]) for p in items
        ),
        urgent=sum(
            any(b["offer"] and b["days"] <= 3 for b in p["batches"]) for p in items
        ),
        net=money(sum((b["offer"].price * b["quantity"] for b in batches), D(0))),
        stock=money(sum((b["base"] * b["quantity"] for b in batches), D(0))),
    )
