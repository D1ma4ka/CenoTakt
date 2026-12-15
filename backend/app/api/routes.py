from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import database
from app.models.tables import Link, Log, Product, Saved, State
from app.modules.analytics.metrics import active, metrics, totals
from app.modules.datamatrix.parser import parse
from app.modules.integrations.adapters import statuses
from app.modules.pricing.engine import Experiment, Plan, metadata, simulate
from app.modules.products.catalog import render
from app.repositories.catalog import current, products, update
from app.schemas.catalog import ProductData, Scan, Scenario
from app.services.demo import history, seed, snapshot

router = APIRouter(prefix="/api/v1")
DB = Annotated[Session, Depends(database)]


def get(db, table, key):
    item = db.get(table, key)
    if not item:
        raise HTTPException(404, "Запись не найдена")
    return item


def catalog(db, plan):
    return [render(p, plan, date.today()) for p in products(db)]


def commit(db, message):
    db.add(Log(message=message))
    snapshot(db, date.today(), totals(active(catalog(db, current(db)))))
    db.commit()
    return {"ok": True}


@router.get("/overview")
def overview(db: DB):
    plan = current(db)
    items = catalog(db, plan)
    stats = metrics(items)
    series = [h for h in history(db) if h["day"] < date.today()]
    series.append(dict(day=date.today(), **totals(active(items))))
    return {
        "today": date.today(),
        "products": items,
        "plan": plan,
        "defaults": Plan(),
        "models": metadata(),
        "metrics": stats,
        "history": series[-30:],
        "integrations": statuses(db.bind.dialect.name),
        "scenarios": db.scalars(select(Saved).order_by(Saved.id.desc())).all(),
        "events": db.scalars(select(Log).order_by(Log.id.desc()).limit(12)).all(),
    }


@router.get("/products")
def listing(db: DB):
    return catalog(db, current(db))


@router.get("/products/{key}")
def detail(key: int, db: DB):
    return render(get(db, Product, key), current(db), date.today())


def save(db, p, data, verb):
    update(db, p, data)
    result = render(p, current(db), date.today())
    commit(db, f"{verb} · {p.name}")
    return result


@router.post("/products", status_code=201)
def create(data: ProductData, db: DB):
    return save(db, Product(), data, "Добавлен товар")


@router.put("/products/{key}")
def edit(key: int, data: ProductData, db: DB):
    return save(db, get(db, Product, key), data, "Обновлён товар")


@router.delete("/products/{key}")
def remove(key: int, db: DB):
    p = get(db, Product, key)
    db.delete(p)
    return commit(db, f"Удалён товар · {p.name}")


@router.put("/pricing")
def configure(plan: Plan, db: DB):
    db.get(State, 1).plan = plan.model_dump(mode="json")
    return commit(db, "Обновлены правила цен")


@router.post("/simulate")
def experiment(data: Experiment):
    return simulate(data)


@router.post("/scenarios", status_code=201)
def store(data: Scenario, db: DB):
    simulate(data.experiment)
    db.add(Saved(**data.model_dump(mode="json")))
    return commit(db, f"Сохранён сценарий · {data.name}")


@router.post("/scan")
def scan(data: Scan, db: DB):
    mark = parse(data.code)
    p = db.scalar(select(Product).where(Product.gtin == mark.gtin))
    key = mark.gtin + ":" + mark.serial
    link = db.get(Link, key)
    if data.batch_id is not None:
        b = next((b for b in p.batches if b.id == data.batch_id), None) if p else None
        if not b or (mark.expiry and mark.expiry != b.expires.isoformat()):
            raise ValueError("Код не соответствует партии")
        if link and link.batch_id != b.id:
            raise ValueError("Уже связан с другой партией")
        if not link:
            link = Link(code=key, batch_id=b.id)
            db.add(link)
            commit(db, f"Код связан с партией №{b.id}")
    return {
        "mark": mark,
        "product_id": p.id if p else None,
        "batch_id": link.batch_id if link else None,
    }


@router.post("/reset")
def reset(confirm: Literal["RESET_DEMO"], db: DB):
    seed(db, date.today())
    return {"ok": True}
