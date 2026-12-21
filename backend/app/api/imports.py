"""Двухэтапная приёмка. Изменения сериализованы транзакцией admin."""

import secrets
from datetime import date
from time import time

from fastapi import APIRouter, HTTPException, UploadFile
from sqlalchemy import delete, select

from app.api.auth import DB
from app.api.routes import commit
from app.models.tables import Batch, Link, Product, Receipt, Shop
from app.receiving.documents import MAX_BYTES, extract
from app.schemas.base import Data

router = APIRouter(prefix="/api/v1/imports")
FIELDS = (
    "row",
    "gtin",
    "name",
    "category",
    "lot",
    "expires",
    "quantity",
    "codes_count",
    "status",
    "issues",
    "source",
)
LABELS = ("name", "producer", "category", "pack")
TERMS = ("made", "expires", "base", "cost")


class Confirm(Data):
    preview_id: str


def inventory(db):
    sid = db.info["store"]
    return {
        p.gtin: p for p in db.scalars(select(Product).where(Product.store_id == sid))
    }


def inspect_rows(db, rows, products):
    names = {p.gtin: tuple(getattr(p, k) for k in LABELS) for p in products.values()}
    lots = {(p.gtin, b.lot): b for p in products.values() for b in p.batches if b.lot}
    conditions = {
        k: (str(b.made), str(b.expires), b.base, b.cost) for k, b in lots.items()
    }
    codes = {code for r in rows for code in r["codes"]}
    linked = {
        link.code: link.batch_id
        for link in db.scalars(select(Link).where(Link.code.in_(codes)))
    }
    seen = {}
    for r in rows:
        if r["status"] == "error":
            continue
        key = r["gtin"], r["lot"]
        new = []
        label = tuple(r[k] for k in LABELS)
        terms = tuple(r[k] for k in TERMS)
        issue = None
        if names.setdefault(key[0], label) != label:
            issue = "Не совпадает карточка товара"
        elif conditions.setdefault(key, terms) != terms:
            issue = "Проверьте даты и цены партии"
        for code in r["codes"]:
            if code in linked and (key not in lots or linked[code] != lots[key].id):
                issue = "Код недоступен для этой партии"
            elif code in seen and seen[code] != key:
                issue = "Код указан для разных партий"
            elif code not in linked and code not in seen:
                new.append(code)
            seen[code] = key
        r["new"] = new
        if issue:
            r["status"] = "error"
            r["issues"].append(issue)
        elif len(new) < len(r["codes"]):
            if not new:
                r["status"] = "duplicate"
            r["issues"].append(f"Уже учтено кодов: {len(r['codes']) - len(new)}")
    return all(r["status"] != "error" for r in rows)


@router.post("/preview")
def preview(file: UploadFile, db: DB):
    sid = db.info["store"]
    products = inventory(db)
    known = {
        (p.gtin, b.lot): str(b.expires)
        for p in products.values()
        for b in p.batches
        if b.lot
    }
    rows = extract(
        file.file.read(MAX_BYTES + 1), file.filename or "", date.today(), known
    )
    ok = inspect_rows(db, rows, products)
    public = [{k: r.get(k) for k in FIELDS} for r in rows]
    token = secrets.token_urlsafe(24)
    db.execute(
        delete(Receipt).where(
            Receipt.store_id == sid, Receipt.expires <= time(), Receipt.result.is_(None)
        )
    )
    if ok:
        db.add(
            Receipt(
                id=token,
                store_id=sid,
                owner=db.info["access"].digest,
                revision=db.get(Shop, sid).revision,
                expires=int(time()) + 900,
                rows=rows,
            )
        )
    db.commit()
    return {"preview_id": token, "can_commit": ok, "rows": public}


@router.post("/confirm")
def confirm(data: Confirm, db: DB):
    sid = db.info["store"]
    ticket = db.scalar(
        select(Receipt).where(
            Receipt.id == data.preview_id,
            Receipt.store_id == sid,
            Receipt.owner == db.info["access"].digest,
        )
    )
    if not ticket:
        raise HTTPException(404, "Предпросмотр недоступен")
    if ticket.result:
        return {**ticket.result, "replayed": True}
    if ticket.expires <= time() or ticket.revision != db.get(Shop, sid).revision:
        raise HTTPException(409, "Нужен новый предпросмотр")
    products = inventory(db)
    rows = ticket.rows
    previous = [r["new"] for r in rows]
    if not inspect_rows(db, rows, products) or previous != [r["new"] for r in rows]:
        raise HTTPException(409, "Данные изменились. Проверьте файл заново")
    skus = batches = units = duplicates = 0
    for r in rows:
        duplicates += len(r["codes"]) - len(r["new"])
        if not r["new"]:
            continue
        gtin = r["gtin"]
        if gtin not in products:
            products[gtin] = Product(
                gtin=gtin, store_id=sid, **{k: r[k] for k in LABELS}
            )
            db.add(products[gtin])
            skus += 1
        p = products[gtin]
        b = next((x for x in p.batches if x.lot == r["lot"]), None)
        if b is None:
            b = Batch(
                lot=r["lot"],
                made=date.fromisoformat(r["made"]),
                expires=date.fromisoformat(r["expires"]),
                source=r["source"],
                quantity=0,
                base=r["base"],
                cost=r["cost"],
            )
            p.batches.append(b)
            db.flush()
            batches += 1
        for code in r["new"]:
            db.add(Link(store_id=sid, code=code, batch_id=b.id, expires=b.expires))
            b.quantity += 1
            units += 1
    result = {
        "import_id": secrets.token_hex(12),
        "created_skus": skus,
        "created_batches": batches,
        "added_units": units,
        "duplicates": duplicates,
        "replayed": False,
    }
    ticket.result = result
    if units:
        commit(db, f"Приёмка · добавлено {units} шт.")
    else:
        db.commit()
    return result
