"""Дополнение только демомагазина. 60 продуктов × 4 производителя × 2 фасовки."""

from datetime import date, timedelta
from decimal import Decimal as D
from random import Random

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import engine
from app.models.tables import Batch, DemandSignal, Movement, Product, Shop, State
from app.modules.datamatrix.parser import check_digit
from app.modules.pricing.engine import Plan, quote
from app.schemas.demand import DemandInput
from app.services.demo import GROUPS

MAKERS = ("Летнее утро", "Речные дали", "Семейный двор", "Северный сад")
PACKS = (
    ("250 г", "450 г"),
    ("150 г", "300 г"),
    ("400 г", "800 г"),
    ("500 г", "1 кг"),
    ("230 г", "360 г"),
    ("330 мл", "1 л"),
)


def extend(db, today):
    if (
        db.info.get("store", 1) != 1
        or db.get(Shop, 1).slug != "demo"
        or not db.get(State, 1)
    ):
        raise ValueError("Нужен инициализированный демомагазин")
    db.info["store"] = 1
    existing = set(db.scalars(select(Product.gtin).where(Product.store_id == 1)))
    plan = Plan.model_validate(db.get(State, 1).plan)
    added = []
    for i in range(480):
        rng = Random(170100 + i)
        index = i % 60
        group = index % 6
        category, _, start, names = GROUPS[group]
        body = f"02990000{i + 1:05d}"
        gtin = body + check_digit(body)
        if gtin in existing:
            continue
        name = names.split("|")[index // 6].split(" · ")[0]
        packs = (
            ("250 мл", "500 мл")
            if group == 0 and index // 6 in (0, 1, 5, 8, 9)
            else PACKS[group]
        )
        size = i // 240
        p = Product(
            store_id=1,
            name=name,
            pack=packs[size],
            category=category,
            gtin=gtin,
            producer=MAKERS[(i // 60) % 4],
        )
        base = (start + rng.randint(-8, 50)) * (100 + size * 55)
        quote(D(base) / 100, 0, plan)
        for j in range(2 if i % 5 == 0 else 1):
            days = (
                10
                if j
                else 0
                if i == 0
                else -1
                if i % 37 == 0
                else rng.randint(0, (14, 4, 10, 9, 3, 18)[group])
            )
            stock = (
                4 if j else 48 if i == 0 else 0 if i % 31 == 0 else rng.randint(4, 70)
            )
            p.batches.append(
                Batch(
                    lot=f"D{i}-{j}",
                    source="synthetic",
                    made=today - timedelta(days=rng.randint(3, 8)),
                    expires=today + timedelta(days=days),
                    base=base,
                    cost=base * rng.randint(45, 80) // 100,
                    quantity=stock,
                )
            )
        db.add(p)
        added.append((i, p))
    db.flush()
    for i, p in added:
        # Изолированные примеры только для новых демонстрационных SKU.
        if 2 <= i < 32 and 0 <= (p.batches[0].expires - today).days <= 6:
            signal = DemandInput(
                day=today,
                history_through=today - timedelta(days=1),
                store_days=224,
                sales_0=(420, 355, 630),
                sales_30=(780, 650, 1100),
                sales_50=(1200, 900, 1650),
                visitors_before=(165, 400, 745)[i % 3],
                visitors_reference=400,
                track_from_open=True,
            )
            db.add(
                DemandSignal(
                    store_id=1,
                    product_id=p.id,
                    gtin=p.gtin,
                    category=p.category,
                    source="synthetic",
                    payload=signal.model_dump(mode="json"),
                )
            )
        if i % 13 == 1:
            continue
        for b in p.batches:
            for offset in range(1, 4):
                day = today - timedelta(days=offset)
                fields = {
                    "day": day,
                    "batch_id": b.id,
                    "lot": b.lot,
                    "store_id": 1,
                    "gtin": p.gtin,
                    "base": b.base,
                    "cost": b.cost,
                    "cashback": 0,
                    "terms": {"source": "demo-v3", "price": b.base},
                }
                db.add(Movement(**fields, kind="observed", quantity=0))
                units = (i + offset) % 9
                if i % 17 != 2 and units:
                    db.add(Movement(**fields, kind="sale", quantity=units))
    if added:
        db.get(Shop, 1).revision += 1
    return len(added)


if __name__ == "__main__":
    from app.api.routes import commit

    with Session(engine) as db:
        count = extend(db, date.today())
        if count:
            commit(db, f"Дополнен демокаталог на {count} позиций")
        print(f"Добавлено позиций: {count}")
