from sqlalchemy import select

from app.models.tables import Batch, Link, Product, State
from app.modules.pricing.engine import Plan
from app.schemas.catalog import ProductData


def current(db):
    return Plan.model_validate(db.get(State, db.info["store"]).plan)


def products(db):
    return db.scalars(
        select(Product).where(Product.store_id == db.info["store"]).order_by(Product.id)
    ).all()


def update(db, p: Product, data: ProductData):
    if (
        p.gtin
        and p.gtin != data.gtin
        and db.scalar(select(Link).join(Batch).where(Batch.product_id == p.id))
    ):
        raise ValueError("GTIN уже связан с маркировкой")
    for key, value in data.model_dump(exclude={"batches"}).items():
        if key == "pack" and key not in data.model_fields_set:
            continue
        setattr(p, key, value)
    existing = {b.id: b for b in p.batches}
    new = []
    for row in data.batches:
        batch = Batch() if row.id is None else existing.pop(row.id, None)
        if batch is None:
            raise ValueError("Некорректный идентификатор партии")
        batch.made = row.made
        batch.expires = row.expires
        batch.quantity = row.quantity
        batch.base = int(row.base * 100)
        batch.cost = int(row.cost * 100)
        new.append(batch)
    p.batches = new
    db.add(p)
    db.flush()
