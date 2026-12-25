"""Одна цепочка для чтения, записи снимков и публичной витрины."""

from sqlalchemy import select

from app.models.tables import Link, State
from app.modules.inventory.status import annotate, observations
from app.modules.products.catalog import render
from app.repositories.catalog import products
from app.services.demand import prepare


def catalog(db, plan, today, only=None, *, with_forecast=True):
    sid = db.info["store"]
    mode = db.get(State, sid).pricing_mode
    keys = [b.id for b in only.batches] if only else None
    data = observations(db, today, keys)
    advise = prepare(db, today, only)
    linked = {}
    query = select(Link.batch_id, Link.expires).where(
        Link.store_id == sid, Link.expires.is_not(None)
    )
    if keys is not None:
        query = query.where(Link.batch_id.in_(keys))
    for key, expiry in db.execute(query):
        linked.setdefault(key, set()).add(expiry)
    items = [
        render(p, plan, today, mode, data, linked, advise, with_forecast=with_forecast)
        for p in ([only] if only else products(db))
    ]
    return annotate(db, items, today, data)
