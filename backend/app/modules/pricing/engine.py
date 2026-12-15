"""Демо-правила. Денежные входы и выходы в рублях."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from typing import Annotated, Self

from pydantic import Field, model_validator

from app.schemas.base import Data

Money = Annotated[D, Field(gt=0, le=999999, decimal_places=2)]
Percent = Annotated[D, Field(ge=0, le=100, decimal_places=2)]


class Input(Data):
    base: Money
    cost: Money
    days: int = Field(ge=0, le=365)
    quantity: int = Field(ge=1, le=100000)


@dataclass(frozen=True)
class Parameter:
    label: str
    default: D
    low: D
    high: D
    integer: bool = False


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    description: str
    params: dict[str, Parameter]
    calculate: Callable[[D, int, dict[str, D]], D]
    version: str = "1.0"
    validate: Callable[[dict[str, D]], None] | None = None


def validate_step(params):
    if params["rate"] > params["last"]:
        raise ValueError("Вторая скидка должна быть не меньше первой")


def discount(price, percent):
    return price * (100 - percent) / 100


def step(price, days, p):
    rate = (
        p["last"]
        if days <= p["threshold"] / 2
        else p["rate"]
        if days <= p["threshold"]
        else D(0)
    )
    return discount(price, rate)


def linear(price, days, p):
    return discount(price, p["rate"] * max(0, p["window"] - days) / p["window"])


def rate(label, value):
    return Parameter(label, D(value), D(0), D(100))


def window(value):
    return Parameter("Период, дней", D(value), D(1), D(365), True)


MODELS = {
    m.id: m
    for m in [
        Model(
            "fixed",
            "Фиксированная",
            "Заменяет цену заданной суммой.",
            {"price": Parameter("Цена, ₽", D(89), D("0.01"), D(999999))},
            lambda price, days, p: p["price"],
        ),
        Model(
            "percent",
            "Процентная",
            "Снижает входную цену на указанный процент.",
            {"rate": rate("Скидка, %", 15)},
            lambda price, days, p: discount(price, p["rate"]),
        ),
        Model(
            "step",
            "Ступенчатая",
            "Вторая скидка действует во второй половине периода, включая день окончания.",
            {
                "threshold": window(4),
                "rate": rate("Первая скидка, %", 15),
                "last": rate("Вторая скидка, %", 35),
            },
            step,
            validate=validate_step,
        ),
        Model(
            "linear",
            "Линейная",
            "Скидка равномерно растёт до максимума в последний день.",
            {"window": window(7), "rate": rate("Максимум, %", 40)},
            linear,
        ),
    ]
}


def metadata():
    return [
        {
            "id": m.id,
            "name": m.name,
            "version": m.version,
            "description": m.description,
            "params": m.params,
        }
        for m in MODELS.values()
    ]


class Rule(Data):
    model: str
    enabled: bool = True
    params: dict[str, D] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check(self) -> Self:
        m = MODELS.get(self.model)
        if not m or self.params.keys() - m.params.keys():
            raise ValueError("Неизвестная модель или параметр")
        for key, spec in m.params.items():
            value = self.params.setdefault(key, spec.default)
            if not spec.low <= value <= spec.high or value != round(
                value, 0 if spec.integer else 2
            ):
                raise ValueError(f"{spec.label} вне диапазона")
        if m.validate:
            m.validate(self.params)
        return self


class Plan(Data):
    floor: Money = D("0.01")
    ceiling: Money = D(999999)
    cap: Percent = D(50)
    rules: list[Rule] = Field(
        default_factory=lambda: [Rule(model="step")], max_length=8, min_length=1
    )

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.floor > self.ceiling:
            raise ValueError("Минимум выше максимума")
        return self


def money(value: D) -> D:
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


class Quote(Data):
    price: D
    saving: D
    explanation: str


def quote(base: D, days: int, plan: Plan) -> Quote:
    if days < 0 or base <= 0:
        raise ValueError("Продажа недоступна")
    from decimal import ROUND_CEILING

    low = max(
        plan.floor, discount(base, plan.cap).quantize(D(".01"), rounding=ROUND_CEILING)
    )
    high = min(base, plan.ceiling)
    if low > high:
        raise ValueError(f"Границы несовместимы с базовой ценой {base} ₽")
    price = base
    steps = []
    for rule in plan.rules:
        if rule.enabled:
            model = MODELS[rule.model]
            previous = price
            price = model.calculate(price, days, rule.params)
            reduction = (
                f" −{money((previous - price) * 100 / previous):f}%"
                if previous > price
                else ""
            )
            steps.append(
                f"{model.name}{reduction} → {money(price)} ₽".replace(".", ",")
            )
    result = max(low, min(high, money(price)))
    if result != money(price):
        steps.append(f"Лимит → {result} ₽")
    return Quote(
        price=result,
        saving=base - result,
        explanation=" · ".join(steps) or "Базовая цена",
    )


class Experiment(Input):
    plan: Plan
    sold: Percent = D(85)
    baseline: Percent = D(65)


def simulate(x: Experiment):
    series = []
    for day in range(x.days, -1, -1):
        q = quote(x.base, day, x.plan)
        series.append(
            {"day": day, "price": q.price, "base": x.base, "saving": q.saving}
        )
    # Продажи равномерно распределены по дням. Доли единиц — математическое ожидание.
    average = sum(p["price"] for p in series) / len(series)
    units = x.quantity * x.sold / 100
    before = x.quantity * x.baseline / 100
    return {
        "series": series,
        "quote": q,
        "average": money(average),
        "savings": money((x.base - average) * units),
        "avoided": money((units - before) * x.cost),
        "revenue": money(units * average),
        "margin": money(units * average - x.cost * x.quantity),
        "original": money(before * x.base - x.cost * x.quantity),
    }
