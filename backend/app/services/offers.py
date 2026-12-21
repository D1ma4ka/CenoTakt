"""Одна цепочка для чтения, записи снимков и публичной витрины."""

from sqlalchemy import select

from app.models.tables import Link, State
from app.modules.inventory.status import annotate, observations
from app.modules.products.catalog import render
from app.repositories.catalog import products


def catalog(db, plan, today, only=None):
    sid = db.info["store"]
    mode = db.get(State, sid).pricing_mode
    data = observations(db, today)
    linked = {}
    for key, expiry in db.execute(
        select(Link.batch_id, Link.expires).where(
            Link.store_id == sid, Link.expires.is_not(None)
        )
    ):
        linked.setdefault(key, set()).add(expiry)
    items = [
        render(p, plan, today, mode, data, linked)
        for p in ([only] if only else products(db))
    ]
    return annotate(db, items, today, data)
