"""Демооперации для исходных товаров P1. Генератор не изменяет текущие остатки."""

from datetime import timedelta
from decimal import Decimal as D
from random import Random

from sqlalchemy import select

from app.models.tables import Link, Movement, Product, State
from app.modules.datamatrix.parser import check_digit
from app.modules.pricing.engine import MODELS, Plan, quote


def initialize(db, today, groups):
    state = db.get(State, 1)
    if state.ledger_ready:
        return
    plan = Plan()
    rng = Random(471)
    products = {
        p.gtin: p for p in db.scalars(select(Product).where(Product.store_id == 1))
    }
    demo = []
    for i in range(60):
        category, producer, start, names = groups[i % 6]
        body = f"02000000{i + 1:05d}"
        p = products.get(body + check_digit(body))
        if (
            not p
            or p.name != names.split("|")[i // 6]
            or p.producer != producer
            or p.category != category
        ):
            continue
        if not p.pack:
            p.pack = (
                p.name.split(" · ")[-1]
                if " · " in p.name
                else ["200 г", "120 г", "400 г", "500 г", "250 г", "500 мл"][i % 6]
            )
        if i == 0 and p.batches and not db.get(Link, p.gtin + ":SHOW01"):
            db.add(Link(store_id=1, code=p.gtin + ":SHOW01", batch_id=p.batches[0].id))
        demo.append((p, start))

    def add(day, kind, p=None, lot="", qty=0, base=0, cost=None, days=0, batch=None):
        terms = {}
        cashback = 0
        if kind in {"sale", "cancel", "return"}:
            result = quote(D(base) / 100, days, plan)
            cashback = int(result.saving * 100)
            terms = {
                "plan": plan.model_dump(mode="json"),
                "versions": {r.model: MODELS[r.model].version for r in plan.rules},
                "days": days,
                "price": int(result.price * 100),
            }
        db.add(
            Movement(
                store_id=1,
                day=day,
                kind=kind,
                batch_id=batch,
                gtin=p.gtin if p else "",
                lot=lot,
                quantity=qty,
                base=base,
                cost=cost,
                cashback=cashback,
                terms=terms,
            )
        )

    if demo:
        for index in range(180, 0, -1):
            day = today - timedelta(days=index)
            add(day, "closed")
            for j in range(3):
                p, start = demo[rng.randrange(len(demo))]
                lot = f"archive-{day}-{j}"
                base = (start + rng.randint(-10, 50)) * 100 + 90
                cost = base * 66 // 100
                remaining = rng.randint(0, 4)
                units = rng.randint(3, 14) + (4 if day.weekday() >= 5 else 0)
                add(day, "sale", p, lot, units, base, cost, remaining)
                if j == 0 and index % 5 == 0:
                    add(
                        day,
                        "return" if index % 10 else "cancel",
                        p,
                        lot,
                        1,
                        base,
                        cost,
                        remaining,
                    )
                if remaining == 0:
                    add(day, "writeoff", p, lot, rng.randint(1, 7), base, cost)
        for p, _ in demo:
            for b in p.batches:
                for offset in range(3, 0, -1):
                    day = today - timedelta(days=offset)
                    if not b.made <= day <= b.expires:
                        continue
                    lot = f"P1-{b.id}"
                    add(day, "observed", p, lot, batch=b.id)
                    if b.id % 8 != 1:
                        add(
                            day,
                            "sale",
                            p,
                            lot,
                            rng.randint(1, 6),
                            b.base,
                            b.cost,
                            (b.expires - day).days,
                            b.id,
                        )
    state.ledger_ready = True
