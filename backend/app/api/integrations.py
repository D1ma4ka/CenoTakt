"""Локальная граница обмена. Платёжные реквизиты и личности покупателей не нужны."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AfterValidator, Field
from sqlalchemy import select

from app.api.auth import DB
from app.api.routes import commit
from app.models.tables import DemandSignal, Movement, Product
from app.modules.datamatrix.parser import valid
from app.repositories.catalog import current
from app.schemas.base import Data
from app.schemas.demand import DemandInput, EventId
from app.services.demand import set_signal
from app.services.offers import catalog

router = APIRouter(prefix="/api/v1/integrations", tags=["Обмен с сетью и лояльностью"])
GTIN = Annotated[str, AfterValidator(valid)]


class RetailRow(Data):
    gtin: GTIN
    demand: DemandInput


class RetailInput(Data):
    items: list[RetailRow] = Field(min_length=1, max_length=100)


class RetailResult(Data):
    received: int
    updated: int


@router.put("/retail/demand", summary="Обновить обезличенные наблюдения по GTIN")
def retail(data: RetailInput, db: DB) -> RetailResult:
    sid, today = db.info["store"], date.today()
    signals = {row.gtin: row.demand for row in data.items}
    if len(signals) != len(data.items):
        raise HTTPException(422, "Повтор GTIN в пакете")
    products = db.scalars(
        select(Product).where(Product.store_id == sid, Product.gtin.in_(signals.keys()))
    ).all()
    if len(products) != len(signals):
        raise HTTPException(404, "Не все товары найдены в магазине")
    previous = {
        row.product_id: row
        for row in db.scalars(
            select(DemandSignal).where(
                DemandSignal.store_id == sid,
                DemandSignal.product_id.in_([p.id for p in products]),
            )
        )
    }
    updated = sum(
        set_signal(db, p, signals[p.gtin], today, previous.get(p.id)) for p in products
    )
    if updated:
        commit(db, f"Данные спроса от сети · обновлено товаров {updated}")
    return RetailResult(received=len(products), updated=updated)


class QuoteRequest(Data):
    gtin: GTIN
    batch_id: int = Field(strict=True, gt=0)
    quantity: int = Field(strict=True, ge=1, le=100_000)


class SaleReference(Data):
    event_id: EventId


class LoyaltyResult(Data):
    kind: Literal["quote", "recorded_sale"]
    currency: Literal["RUB"] = "RUB"
    quantity: int
    checkout_kopecks: int
    cashback_kopecks: int
    net_kopecks: int
    payout_enabled: Literal[False] = False


def amounts(kind, quantity, base, saving):
    return LoyaltyResult(
        kind=kind,
        quantity=quantity,
        checkout_kopecks=quantity * base,
        cashback_kopecks=quantity * saving,
        net_kopecks=quantity * (base - saving),
    )


@router.post("/loyalty/quote", summary="Проверить предложение без резервирования")
def quote(data: QuoteRequest, db: DB) -> LoyaltyResult:
    product = db.scalar(
        select(Product).where(
            Product.store_id == db.info["store"], Product.gtin == data.gtin
        )
    )
    if product is None:
        raise HTTPException(404, "Товар не найден")
    rows = catalog(db, current(db), date.today(), product)[0]["batches"]
    row = next((b for b in rows if b["id"] == data.batch_id), None)
    if row is None:
        raise HTTPException(404, "Партия не найдена")
    if not row["offer"] or row["quantity"] < data.quantity:
        raise HTTPException(409, "Предложение недоступно для этого количества")
    return amounts(
        "quote", data.quantity, int(row["base"] * 100), int(row["offer"].saving * 100)
    )


@router.post("/loyalty/sale", summary="Сверить суммы по сохранённой строке продажи")
def recorded(data: SaleReference, db: DB) -> LoyaltyResult:
    sale = db.scalar(
        select(Movement).where(
            Movement.store_id == db.info["store"],
            Movement.kind == "sale",
            Movement.event_id == data.event_id,
        )
    )
    if sale is None:
        raise HTTPException(404, "Продажа не найдена")
    return amounts("recorded_sale", sale.quantity, sale.base, sale.cashback)
