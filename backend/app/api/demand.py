"""Ввод внутренних наблюдений магазина. Реальных списаний денег и выплат нет."""

from datetime import date

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.auth import DB
from app.api.routes import amounts, commit, get
from app.models.tables import DemandSignal, Movement, Product
from app.repositories.catalog import current
from app.schemas.demand import DemandInput, SaleInput
from app.services.offers import catalog

router = APIRouter(prefix="/api/v1/products")


def existing(db, key):
    return db.scalar(
        select(DemandSignal).where(
            DemandSignal.store_id == db.info["store"], DemandSignal.product_id == key
        )
    )


@router.put("/{key}/demand")
@amounts
def record(key: int, data: DemandInput, db: DB):
    product = get(db, Product, key)
    today = date.today()
    if data.day != today:
        raise ValueError("Счётчики нужны за текущий день магазина")
    row = existing(db, key) or DemandSignal(store_id=db.info["store"], product_id=key)
    row.gtin, row.category = product.gtin, product.category
    row.source = "store"
    row.payload = data.model_dump(mode="json")
    db.add(row)
    result = catalog(db, current(db), today, product)[0]
    commit(db, f"Обновлены данные спроса · {product.name}")
    return result


@router.delete("/{key}/demand")
def clear(key: int, db: DB):
    product = get(db, Product, key)
    row = existing(db, key)
    if row is None:
        return {"ok": True}
    db.delete(row)
    return commit(db, f"Отключены данные спроса · {product.name}")


@router.post("/{key}/sales")
def sale(key: int, data: SaleInput, db: DB):
    sid = db.info["store"]
    purchase = {
        "product_id": key,
        "batch_id": data.batch_id,
        "quantity": data.quantity,
        "base": int(data.base * 100),
        "cashback": int(data.cashback * 100),
    }
    prior = db.scalar(
        select(Movement).where(
            Movement.store_id == sid, Movement.event_id == data.event_id
        )
    )
    if prior is not None:
        if prior.terms.get("purchase") != purchase:
            raise HTTPException(409, "Этот номер уже использован для другой продажи")
        return {
            "event_id": data.event_id,
            "replayed": True,
            "quantity_after": prior.terms["quantity_after"],
        }
    product = get(db, Product, key)
    batch = next((b for b in product.batches if b.id == data.batch_id), None)
    if not batch:
        raise HTTPException(404, "Партия не найдена")
    if batch.quantity < data.quantity:
        raise HTTPException(409, "Недостаточно товара")
    today = date.today()
    plan = current(db)
    rows = catalog(db, plan, today, product)[0]["batches"]
    row = next(r for r in rows if r["id"] == batch.id)
    offer = row["offer"]
    if not offer or data.base != row["base"] or data.cashback != offer.saving:
        raise HTTPException(
            409, "Предложение изменилось или недоступно. Обновите данные партии"
        )
    batch.quantity -= data.quantity
    mode = row["calculation"]["mode"]
    terms = {
        "purchase": purchase,
        "quantity_after": batch.quantity,
        "mode": mode,
        "plan": plan.model_dump(mode="json"),
        "model": row["recommendation"].model if mode == "auto" else "rules",
        "policy": row["calculation"].get("policy") if mode == "auto" else None,
        "price": int(offer.price * 100),
        "source": row["calculation"]["source"],
        "hour": row["calculation"].get("hour"),
    }
    db.add(
        Movement(
            store_id=sid,
            day=today,
            gtin=product.gtin,
            batch_id=batch.id,
            event_id=data.event_id,
            kind="sale",
            lot=batch.lot or f"P1-{batch.id}",
            quantity=data.quantity,
            base=batch.base,
            cost=batch.cost,
            cashback=purchase["cashback"],
            terms=terms,
        )
    )
    remaining = batch.quantity
    commit(db, f"Продано {data.quantity} шт. · {product.name}")
    return {"event_id": data.event_id, "replayed": False, "quantity_after": remaining}
