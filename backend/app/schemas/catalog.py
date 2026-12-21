from datetime import date
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from app.modules.datamatrix.parser import valid
from app.modules.pricing.engine import Experiment, Money
from app.schemas.base import Data

Label = Annotated[str, Field(min_length=1, max_length=100)]


class BatchData(Data):
    id: int | None = None
    made: date
    expires: date
    base: Money
    cost: Money
    quantity: int = Field(ge=0, le=100000)

    @model_validator(mode="after")
    def dates(self) -> Self:
        if self.made > date.today() or self.made > self.expires:
            raise ValueError("Проверьте дату выпуска и срок годности")
        return self


class ProductData(Data):
    name: Label
    producer: Label
    pack: str | None = Field(default=None, max_length=40)
    category: Label
    gtin: str
    batches: list[BatchData] = Field(min_length=1, max_length=100)
    _gtin = field_validator("gtin")(valid)


class Scenario(Data):
    name: Label
    experiment: Experiment


class Scan(Data):
    code: Label
    batch_id: int | None = None
