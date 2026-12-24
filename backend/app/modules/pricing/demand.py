"""Доступный на момент решения спрос одного SKU. Коэффициенты демонстрационные."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

from app.modules.pricing.risk import Evidence

# Шт./день, чувствительность к выгоде и летнее изменение в процентах.
PROFILES = {
    "молочные": (8, 110, -5),
    "хлеб": (9, 95, -5),
    "выпечка": (6, 105, -10),
    "мясо": (5, 120, 10),
    "овощи": (7, 105, 15),
    "фрукты": (7, 110, 20),
    "готовая еда": (6, 115, -5),
    "напитки": (8, 95, 35),
}
WEEK = (94, 92, 96, 100, 108, 116, 94)
SEASON = (-100, -85, -50, 0, 50, 85, 100, 85, 50, 0, -50, -85)


# Промилле, воспроизводятся app.experiment.calibrate_store на dev.
CURVE = (0, 29, 109, 231, 384, 560, 749, 941, 1126, 1296, 1439)
HISTORY = (348, 429, 844, 998, 1149, 1695, 2152)
SHORT = (247, 422, 665, 1038, 1427, 1772, 2536)


def response_at(rate: D) -> D:
    point = min(D(10), rate * 20)
    i = min(9, int(point))
    return (CURVE[i] + (point - i) * (CURVE[i + 1] - CURVE[i])) / 1000


def category(label: str) -> str:
    name = " ".join(label.casefold().split())
    if name in {"молочные продукты", "молочная продукция"}:
        return "молочные"
    return name


def calendar(day: date, summer: int) -> D:
    return (
        D(WEEK[day.weekday()]) / 100 * (1 + D(summer * SEASON[day.month - 1]) / 10000)
    )


def remaining(hour: int) -> D:
    """Доля потока до закрытия, три периода местного дня."""
    return (
        sum(
            (
                D(weight) * max(0, end - max(hour, start)) / (end - start)
                for start, end, weight in ((8, 13, 30), (13, 17, 26), (17, 22, 44))
            ),
            D(0),
        )
        / 100
    )


@dataclass(frozen=True)
class Observation:
    day: date
    sold: int  # продажи после отмен по SKU за полный день
    rate: D = D(0)  # доля выгоды в ранее наблюдавшихся продажах
    sold_out: bool = False  # спрос ограничивался остатком


@dataclass(frozen=True)
class Market:
    hour: int = 8
    history: tuple[Observation, ...] = ()
    prior_daily: D | None = None
    elasticity: D | None = None
    store_share: D = D(1)
    return_rate: D = D("0.02")
    disposal: D = D(0)  # дополнительные ₽ за списанную единицу

    def __post_init__(self):
        values = (
            self.prior_daily,
            self.elasticity,
            self.store_share,
            self.return_rate,
            self.disposal,
        )
        if any(
            v is not None and (not isinstance(v, (D, int)) or not D(v).is_finite())
            for v in values
        ):
            raise ValueError("Для параметров рынка нужны конечные десятичные числа")
        if not isinstance(self.hour, int) or not 0 <= self.hour <= 23:
            raise ValueError("Час магазина вне диапазона")
        if not 0 <= self.store_share <= 1 or not 0 <= self.return_rate <= 1:
            raise ValueError("Доли финансирования и возвратов должны быть от 0 до 1")
        if any(
            v is not None and v < 0
            for v in (self.prior_daily, self.elasticity, self.disposal)
        ):
            raise ValueError("Отрицательный параметр рынка")


@dataclass(frozen=True)
class Demand:
    daily: D
    elasticity: D
    summer: int
    days: int
    known_category: bool


def estimate(lots: list[Evidence], market: Market) -> Demand:
    """Один темп на товар. Используем историю SKU или совместимые агрегаты P3."""
    today = lots[0].today
    key = category(lots[0].category)
    prior, response, summer = PROFILES.get(key, (6, 100, 0))
    daily = market.prior_daily if market.prior_daily is not None else D(prior)
    elasticity = (
        market.elasticity if market.elasticity is not None else D(response) / 100
    )
    seen = set()
    exposure = sales = D(0)
    days = 0
    for row in market.history:
        age = (today - row.day).days
        if (
            age <= 0
            or row.day in seen
            or not isinstance(row.sold, int)
            or row.sold < 0
            or not isinstance(row.rate, (D, int))
            or not D(row.rate).is_finite()
            or not 0 <= row.rate <= 1
        ):
            raise ValueError("Проверьте дни истории, продажи и ставки")
        seen.add(row.day)
        if age > 28 or row.sold_out:
            continue
        weight = D(7) / (6 + age)
        factor = 1 + elasticity * response_at(row.rate)
        sales += row.sold * weight
        exposure += weight * calendar(row.day, summer) * factor
        days += 1
    if not market.history:
        # Партийные суммы P3 за одно и то же окно. Не складываем их с историей SKU.
        observed = [x for x in lots if x.sold is not None and x.observed > 0]
        if observed:
            days = max(x.observed for x in observed)
            sales = D(sum(x.sold for x in observed))
            exposure = D(days)
    # Один условный день категории. Нулевые наблюдения отличаются от пропуска.
    pace = (sales + daily) / (exposure + 1)
    return Demand(pace, elasticity, summer, days, key in PROFILES)
