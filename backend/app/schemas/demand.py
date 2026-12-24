"""Агрегаты закрытых акций, дневной трафик и подтверждение продажи магазином."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import Field, StrictBool, model_validator

from app.modules.pricing.engine import Money
from app.schemas.base import Data

Counter = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]
Visits = Annotated[int, Field(strict=True, ge=1, le=10_000_000)]
Slots = tuple[Counter, Counter, Counter]


class DemandInput(Data):
    day: date
    history_through: date
    store_days: int = Field(strict=True, ge=224, le=224)
    sales_0: Slots
    sales_30: Slots
    sales_50: Slots
    visitors_before: Visits
    visitors_reference: Visits
    track_from_open: StrictBool = False

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.history_through >= self.day:
            raise ValueError("Акции должны быть завершены до дня расчёта")
        if min(sum(s) for s in (self.sales_0, self.sales_30, self.sales_50)) <= 0:
            raise ValueError("Нужны наблюдения для всех трёх групп")
        return self


EventId = Annotated[
    str, Field(min_length=1, max_length=96, pattern=r"^[a-zA-Z0-9._:-]+$")
]


class SaleInput(Data):
    event_id: EventId
    batch_id: int = Field(strict=True, gt=0)
    quantity: int = Field(strict=True, ge=1, le=100000)
    base: Money
    cashback: Decimal = Field(ge=0, le=999999, decimal_places=2)
