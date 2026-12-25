from datetime import date
from decimal import Decimal
from functools import wraps
from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.auth import DB, RawDB
from app.models.tables import (
    AdviceChange,
    Batch,
    Link,
    Log,
    Product,
    Saved,
    Shop,
    State,
)
from app.modules.analytics.benchmarks import results
from app.modules.analytics.ledger import report
from app.modules.analytics.metrics import active, metrics, totals
from app.modules.datamatrix.parser import parse
from app.modules.integrations.adapters import statuses
from app.modules.inventory.status import OBSERVATION_DAYS, SOON_DAYS
from app.modules.pricing.engine import Experiment, Plan, metadata, simulate
from app.repositories.catalog import current, update
from app.schemas.base import Data
from app.schemas.catalog import ProductData, Scan, Scenario
from app.services.advice import snapshot_advice
from app.services.demo import history, seed, snapshot
from app.services.offers import catalog as build_catalog

router = APIRouter(prefix="/api/v1")


def wire(value):
    """Денежные поля словарей сериализуем до стандартного преобразования Decimal во float."""
    if isinstance(value, dict):
        return {k: v if k == "percent" else wire(v) for k, v in value.items()}
    if isinstance(value, list):
        return [wire(x) for x in value]
    if isinstance(value, Decimal):
        return format(value, ".2f")
    return value


def amounts(f):
    @wraps(f)
    def endpoint(*args, **kwargs):
        return wire(f(*args, **kwargs))

    return endpoint


def get(db, table, key):
    item = db.scalar(
        select(table).where(table.id == key, table.store_id == db.info["store"])
    )
    if not item:
        raise HTTPException(404, "Запись не найдена")
    return item


def catalog(db, plan):
    return build_catalog(db, plan, date.today())


def commit(db, message):
    sid = db.info["store"]
    db.get(Shop, sid).revision += 1
    db.add(Log(store_id=sid, message=message))
    items = catalog(db, current(db))
    snapshot(db, date.today(), totals(active(items)))
    snapshot_advice(db, items)
    db.commit()
    return {"ok": True}


@router.get("/overview")
@amounts
def overview(db: DB):
    plan = current(db)
    items = catalog(db, plan)
    stats = metrics(items)
    lots = [b for p in items for b in p["batches"]]
    series = [h for h in history(db) if h["day"] < date.today()]
    series.append(dict(day=date.today(), **totals(active(items))))
    return {
        "today": date.today(),
        "pricing_mode": db.get(State, db.info["store"]).pricing_mode,
        "counts": {
            "skus": len(items),
            "batches": len(lots),
            "units": sum(b["quantity"] for b in lots),
            "expiring_batches": sum(
                0 <= b["days"] <= SOON_DAYS and b["quantity"] > 0 for b in lots
            ),
            "expired_batches": sum(b["days"] < 0 and b["quantity"] > 0 for b in lots),
        },
        "products": items,
        "observation": OBSERVATION_DAYS,
        "soon": SOON_DAYS,
        "plan": plan,
        "defaults": Plan(),
        "models": metadata(),
        "metrics": stats,
        "history": series[-30:],
        "integrations": statuses(db.bind.dialect.name),
        "scenarios": db.scalars(
            select(Saved)
            .where(Saved.store_id == db.info["store"])
            .order_by(Saved.id.desc())
        ).all(),
        "events": db.scalars(
            select(Log)
            .where(Log.store_id == db.info["store"])
            .order_by(Log.id.desc())
            .limit(12)
        ).all(),
    }


@router.get("/batches/{key}/recommendations")
def recommendations(key: int, db: DB):
    sid = db.info["store"]
    if (
        db.scalar(
            select(Batch.id)
            .join(Product)
            .where(Batch.id == key, Product.store_id == sid)
        )
        is None
    ):
        raise HTTPException(404, "Партия не найдена")
    changes = db.scalars(
        select(AdviceChange)
        .where(AdviceChange.store_id == sid, AdviceChange.batch_id == key)
        .order_by(AdviceChange.id.desc())
        .limit(30)
    )
    return [{"id": row.id, "at": row.at, **row.payload} for row in changes]


@router.get("/products")
@amounts
def listing(db: DB):
    return catalog(db, current(db))


@router.get("/products/{key}")
@amounts
def detail(key: int, db: DB):
    return build_catalog(db, current(db), date.today(), get(db, Product, key))[0]


def save(db, p, data, verb):
    update(db, p, data)
    result = build_catalog(db, current(db), date.today(), p)[0]
    commit(db, f"{verb} · {p.name}")
    return result


@router.post("/products", status_code=201)
@amounts
def create(data: ProductData, db: DB):
    return save(db, Product(store_id=db.info["store"]), data, "Добавлен товар")


@router.put("/products/{key}")
@amounts
def edit(key: int, data: ProductData, db: DB):
    return save(db, get(db, Product, key), data, "Обновлён товар")


@router.delete("/products/{key}")
def remove(key: int, db: DB):
    p = get(db, Product, key)
    db.delete(p)
    return commit(db, f"Удалён товар · {p.name}")


@router.put("/pricing")
def configure(plan: Plan, db: DB):
    db.get(State, db.info["store"]).plan = plan.model_dump(mode="json")
    return commit(db, "Обновлены правила цен")


@router.post("/simulate")
@amounts
def experiment(data: Experiment, db: DB):
    return simulate(data)


@router.post("/scenarios", status_code=201)
def store(data: Scenario, db: DB):
    simulate(data.experiment)
    db.add(Saved(store_id=db.info["store"], **data.model_dump(mode="json")))
    return commit(db, f"Сохранён сценарий · {data.name}")


@router.post("/scan")
def scan(data: Scan, db: DB):
    mark = parse(data.code)
    p = db.scalar(
        select(Product).where(
            Product.gtin == mark.gtin, Product.store_id == db.info["store"]
        )
    )
    key = mark.gtin + ":" + mark.serial
    link = db.scalar(
        select(Link).where(Link.code == key, Link.store_id == db.info["store"])
    )
    if data.batch_id is not None:
        b = next((b for b in p.batches if b.id == data.batch_id), None) if p else None
        if not b or (mark.expiry and mark.expiry != b.expires.isoformat()):
            raise ValueError("Код не соответствует партии")
        if link and link.batch_id != b.id:
            raise ValueError("Уже связан с другой партией")
        if not link:
            link = Link(
                store_id=db.info["store"],
                expires=date.fromisoformat(mark.expiry) if mark.expiry else None,
                code=key,
                batch_id=b.id,
            )
            db.add(link)
            commit(db, f"Код связан с партией №{b.id}")
    linked = (
        next((b for b in p.batches if b.id == link.batch_id), None)
        if link and p
        else None
    )
    conflict = bool(
        link
        and (
            not linked
            or (link.expires and link.expires != linked.expires)
            or (mark.expiry and mark.expiry != linked.expires.isoformat())
        )
    )
    return {
        "conflict": conflict,
        "mark": mark,
        "product_id": p.id if p else None,
        "batch_id": link.batch_id if link and not conflict else None,
    }


@router.post("/reset")
def reset(confirm: Literal["RESET_DEMO"], db: DB):
    if db.info["store"] != 1:
        raise HTTPException(403, "Сброс доступен только в демомагазине")
    db.get(Shop, 1).revision += 1
    seed(db, date.today(), expanded=True)
    return {"ok": True}


@router.get(
    "/store/benchmarks", summary="Сравнить акции и модели в синтетических опытах"
)
def benchmarks(db: DB):
    try:
        return results()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(503, "Отчёты экспериментов недоступны") from exc


@router.get("/store/report")
@amounts
def store_report(db: DB, days: int = 90, group: Literal["week", "month"] = "week"):
    if days not in {30, 90, 180}:
        raise ValueError("Выберите 30, 90 или 180 дней")
    return report(db, days, group, date.today())


@router.get("/customer")
def storefront(db: RawDB, store: str = "demo"):
    public_store(db, store)
    items = build_catalog(db, current(db), date.today(), with_forecast=False)
    offers = []
    for p in items:
        for b in p["batches"]:
            q = b["offer"]
            offers.append(
                {
                    "name": p["name"],
                    "pack": p["pack"],
                    "category": p["category"],
                    "gtin": p["gtin"],
                    "id": b["id"],
                    "expires": b["expires"],
                    "days": b["days"],
                    "offer": {
                        "price": str(q.price),
                        "saving": str(q.saving),
                        "base": str(b["base"]),
                        "percent": b["percent"],
                        "bonus": str(b["bonus"]),
                    }
                    if q
                    else None,
                    "reason": None if q else b["recommendation"].reasons[0],
                }
            )
    example = db.scalar(
        select(Link)
        .where(Link.store_id == db.info["store"], Link.code.like("%:SHOW01"))
        .order_by(Link.batch_id)
    )
    return {
        "offers": offers,
        "example": f"(01){example.code.split(':')[0]}(21)SHOW01" if example else None,
    }


class Mode(Data):
    pricing_mode: Literal["rules", "auto"]


@router.put("/pricing/mode")
def switch(data: Mode, db: DB):
    db.get(State, db.info["store"]).pricing_mode = data.pricing_mode
    commit(db, "Обновлён режим расчёта")
    return data


def public_store(db, slug):
    sid = db.scalar(select(Shop.id).where(Shop.slug == slug))
    if not sid:
        raise HTTPException(404, "Магазин не найден")
    db.info["store"] = sid


class Search(Data):
    code: str
    store: str = "demo"


@router.post("/customer/scan")
def customer_scan(data: Search, db: RawDB):
    public_store(db, data.store)
    try:
        result = scan(Scan(code=data.code), db)
    except ValueError:
        return {"batch_id": None, "reason": "Проверьте код упаковки"}
    key = result["batch_id"]
    if key:
        p = detail(result["product_id"], db)
        b = next(b for b in p["batches"] if b["id"] == key)
        if not b["offer"]:
            return {"batch_id": None, "reason": b["recommendation"].reasons[0]}
    return {
        "batch_id": key,
        "reason": None
        if key
        else "Срок не совпадает"
        if result["conflict"]
        else "Связь с партией не найдена",
    }
