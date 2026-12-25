"""Демо-оптимизация одной партии. Все суммы в рублях."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING
from decimal import Decimal as D
from statistics import quantiles
from typing import Literal

from app.modules.pricing.engine import discount, money
from app.schemas.base import Data

VERSION = "risk-1.0"
RESPONSE = {
    "Молочные": 110,
    "Молочная продукция": 110,
    "Хлеб": 95,
    "Мясо": 120,
    "Овощи": 105,
}


@dataclass(frozen=True)
class Evidence:
    base: D
    cost: D
    made: date
    expires: date | None
    today: date
    category: str
    stock: int
    sold: int | None
    observed: int
    floor: D = D(".01")
    ceiling: D = D(999999)
    cap: D = D(50)
    conflict: bool = False


class Recommendation(Data):
    status: Literal["ok", "fallback", "unavailable"]
    model: str = VERSION
    price: D | None
    saving: D | None
    reasons: list[str]


def options(x: Evidence) -> list[D]:
    low = max(
        x.floor, discount(x.base, x.cap).quantize(D(".01"), rounding=ROUND_CEILING)
    )
    high = min(x.ceiling, x.base)
    if low > high:
        raise ValueError("Границы несовместимы с базовой ценой")
    return sorted(
        {max(low, min(high, money(discount(x.base, D(r))))) for r in range(0, 101, 5)},
        reverse=True,
    )


def blocked(x: Evidence) -> str | None:
    if x.conflict:
        return "Конфликт маркировки"
    if not x.expires or x.expires < x.made or x.made > x.today:
        return "Проверьте даты партии"
    if x.expires < x.today:
        return "Срок годности истёк"
    if x.stock <= 0:
        return "Нет в наличии"
    return None


CURVE = (0, 49, 137, 243, 359, 474, 585, 686, 776, 851, 910)
SHOCKS = (-16, -9, -4, 0, 4, 9, 16)


def uplift(rate: D) -> D:
    position = min(rate * 20, D(10))
    i = min(9, int(position))
    return (CURVE[i] + (position - i) * (CURVE[i + 1] - CURVE[i])) / 1000


def recommend(x: Evidence, strength: int = 90) -> Recommendation:
    return assess(x, strength, with_forecast=False)[0]


def assess(x: Evidence, strength: int = 90, *, with_forecast: bool = True):
    """Те же семь сценариев, что и при выборе ставки. Для резерва оценки нет."""
    reason = blocked(x)
    if reason:
        return Recommendation(
            status="unavailable", price=None, saving=None, reasons=[reason]
        ), None
    assert x.expires
    days = (x.expires - x.today).days
    life = max(1, (x.expires - x.made).days)
    age = 1 - D(days) / life
    prices = options(x)
    reasons = [f"Осталось {days} дн., в наличии {x.stock} шт."]
    if x.sold is None or x.observed < 3:
        pace = D("6.5")
        spread = D("3.3")
        reasons.append(
            f"Неполная история ({x.observed}/3 дн.), резерв по сроку и темпу 6,5 шт./день"
        )
        status = "fallback"
    else:
        pace = D(x.sold) / x.observed
        spread = (D(".25") + (pace * D(".15")) ** 2).sqrt() if pace else D(0)
        risk = max(D(0), x.stock - pace * (days + 1))
        reasons.append(f"Продано {x.sold} шт. за {x.observed} дн., риск {risk:.1f} шт.")
        status = "ok"
    factor = D(RESPONSE.get(x.category, 100)) * strength / 10000 * (1 + age)
    demands = [max(D(0), pace + spread * n / 10) * (days + 1) for n in SHOCKS]

    def scenarios(p):
        mult = 1 + factor * uplift((x.base - p) / x.base)
        return [min(D(x.stock), d * mult) for d in demands]

    def result(p):
        sales = sum(scenarios(p)) / len(demands)
        return sales * p - x.cost * x.stock

    # Если даже минимальный спрос без акции покрывает весь остаток,
    # при неотрицательном отклике в каждом сценарии продастся одна и та же партия.
    price = (
        max(prices)
        if factor >= 0 and min(demands) >= x.stock
        else max(prices, key=result)
    )
    reasons.append("Максимум ожидаемого результата в границах плана")
    advice = Recommendation(
        status=status, price=money(price), saving=money(x.base - price), reasons=reasons
    )

    if not with_forecast or status != "ok":
        return advice, None
    samples = scenarios(price)
    sales = sum(samples) / len(samples)
    deciles = quantiles(samples, n=10, method="inclusive")
    baseline = sum(scenarios(x.base)) / len(samples)
    return advice, {
        "sales": money(sales),
        "sales_p10": money(deciles[0]),
        "sales_p90": money(deciles[-1]),
        "waste": money(D(x.stock) - sales),
        "cashback": money((x.base - price) * sales),
        "profit": money(price * sales - x.cost * x.stock),
        "without_cashback": {
            "sales": money(baseline),
            "profit": money(x.base * baseline - x.cost * x.stock),
        },
    }
