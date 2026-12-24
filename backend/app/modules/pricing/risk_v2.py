"""Совместный выбор кэшбэка партий одного SKU. Денежные значения в рублях."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import pairwise, product

from app.modules.pricing.demand import (
    HISTORY,
    SHORT,
    Market,
    calendar,
    category,
    estimate,
    remaining,
    response_at,
)
from app.modules.pricing.engine import money
from app.modules.pricing.risk import (
    Evidence,
    Recommendation,
    blocked,
    options,
)

VERSION = "risk-2.0"
WEIGHTS = (1, 2, 4, 6, 4, 2, 1)
MASS = sum(WEIGHTS)
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Supply:
    lot: Evidence
    arrival: date | None = None  # подтверждённая поставка, None — уже на полке


@dataclass(frozen=True)
class Forecast:
    sales: D  # валовые продажи в штуках до возвратов
    low: D
    high: D
    expiry_probability: D
    waste: D  # включая невосстановимые возвраты
    cashback: D  # расходы магазина
    profit: D


@dataclass(frozen=True)
class Decision:
    recommendation: Recommendation
    forecast: Forecast | None = None
    reference: Forecast | None = None  # при минимальном допустимом кэшбэке


@dataclass(frozen=True)
class _Offer:
    price: D
    factor: D
    expense: D


def _offers(lot, demand, market):
    return [
        _Offer(
            D(price),
            1 + demand.elasticity * response_at((lot.base - D(price)) / lot.base),
            money((lot.base - D(price)) * market.store_share),
        )
        for price in options(lot)
    ]


def _windows(lots, starts, demand, hour):
    # Между двумя границами поставки/истечения состав партий постоянен.
    today = lots[0].today
    ends = [(x.expires - today).days + 1 for x in lots]
    begin = [(s - today).days for s in starts]
    edges = sorted(set(begin + ends))
    for left, right in pairwise(edges):
        active = [i for i in range(len(lots)) if begin[i] <= left < ends[i]]
        if not active:
            continue
        exposure = sum(
            calendar(today + day * DAY, demand.summer)
            * (remaining(hour) if day == 0 else 1)
            for day in range(left, right)
        )
        flows = [
            demand.daily * exposure * ratio / 1000
            for ratio in (SHORT if demand.days < 3 else HISTORY)
        ]
        yield active, flows


def _sales(lots, windows, offers):
    counts = [[D(0)] * len(WEIGHTS) for _ in lots]
    for active, flows in windows:
        # Сначала самая выгодная упаковка, при равенстве — ближайший срок.
        order = sorted(active, key=lambda i: (offers[i].price, lots[i].expires, i))
        for k, flow in enumerate(flows):
            for i in order:
                left = lots[i].stock - counts[i][k]
                if not left:
                    continue
                potential = flow * offers[i].factor
                if potential <= left:
                    counts[i][k] += potential
                    break
                counts[i][k] += left
                # Остаток общего потока передаём следующей партии без повторных продаж.
                flow -= left / offers[i].factor
    return counts


def _forecast(lot, offer, counts, market):
    sold = sum(x * w for x, w in zip(counts, WEIGHTS, strict=True)) / MASS
    net = sold * (1 - market.return_rate)
    waste = lot.stock - net
    cashback = net * offer.expense
    profit = net * lot.base - cashback - lot.cost * lot.stock - waste * market.disposal
    prob = (
        D(sum(w for x, w in zip(counts, WEIGHTS, strict=True) if x < lot.stock)) / MASS
    )
    return Forecast(sold, min(counts), max(counts), prob, waste, cashback, profit)


def _search(lots, starts, market):
    demand = estimate(lots, market)
    windows = list(_windows(lots, starts, demand, market.hour))
    grids = [_offers(lot, demand, market) for lot in lots]

    def evaluate(offers):
        counts = _sales(lots, windows, offers)
        return tuple(
            _forecast(lot, offer, c, market)
            for lot, offer, c in zip(lots, offers, counts, strict=True)
        )

    first_expiry = sorted(range(len(lots)), key=lambda i: lots[i].expires)

    def score(offers):
        forecasts = evaluate(offers)
        # Равные планы могут расходиться в последнем разряде Decimal после
        # деления потока. При одинаковой экономике продаём раннюю партию первой.
        return (
            round(sum(x.profit for x in forecasts), 8),
            -round(sum(x.waste for x in forecasts), 8),
            -round(sum(x.cashback for x in forecasts), 8),
            tuple(round(forecasts[i].sales, 8) for i in first_expiry),
            sum(o.price for o in offers),
        )

    initial = tuple(grid[0] for grid in grids)
    reference = evaluate(initial)
    for i, forecast in enumerate(reference):
        if forecast.expiry_probability <= D(".10"):
            grids[i] = grids[i][:1]

    if len(lots) <= 2:
        best = max(product(*grids), key=score)
    else:
        # Ограничиваем поиск для больших групп. Не гарантирует глобальный максимум.
        best = initial
        for _ in range(3):
            previous = best
            for i, grid in enumerate(grids):
                candidates = [best[:i] + (offer,) + best[i + 1 :] for offer in grid]
                best = max(candidates, key=score)
            if best == previous:
                break
    return demand, reference, best, evaluate(best)


def optimize(
    supplies: Sequence[Supply], market: Market | None = None
) -> list[Decision]:
    """Вход — один SKU одного магазина. Порядок ответа совпадает с поставками."""
    if not supplies:
        return []
    market = market or Market()
    today = supplies[0].lot.today
    key = category(supplies[0].lot.category)
    result = {}
    active = []
    starts = []
    for i, supply in enumerate(supplies):
        x = supply.lot
        start = supply.arrival or today
        if x.today != today or category(x.category) != key:
            raise ValueError("Нужны единая дата и категория одного SKU")
        if (
            any(
                not isinstance(v, (D, int)) or not D(v).is_finite()
                for v in (x.base, x.cost, x.floor, x.ceiling, x.cap)
            )
            or not isinstance(x.stock, int)
            or not isinstance(x.observed, int)
            or x.base <= 0
            or x.cost < 0
            or x.floor <= 0
            or x.ceiling < x.floor
            or not 0 <= x.cap <= 100
            or x.observed < 0
            or (
                x.sold is not None
                and (not isinstance(x.sold, int) or x.sold < 0 or not x.observed)
            )
            or any(v != money(D(v)) for v in (x.base, x.cost, x.floor, x.ceiling))
        ):
            raise ValueError("Проверьте цены, ограничения и продажи")
        reason = blocked(x)
        if not reason and not today <= start <= x.expires:
            raise ValueError("Поставка вне горизонта продажи")
        if not reason and x.expires == today and market.hour >= 22:
            reason = "Магазин закрыт до конца срока"
        if reason:
            result[i] = Decision(
                Recommendation(
                    status="unavailable",
                    model=VERSION,
                    price=None,
                    saving=None,
                    reasons=[reason],
                )
            )
        else:
            active.append(i)
            starts.append(start)
    if active:
        lots = [supplies[i].lot for i in active]
        demand, baseline, offers, forecasts = _search(lots, starts, market)
        for j, i in enumerate(active):
            lot = lots[j]
            price = money(offers[j].price)
            ref = baseline[j]
            forecast = forecasts[j]
            reasons = [
                f"Расчётный темп {demand.daily:.2f} шт./день, дней наблюдений {demand.days}",
                f"На полке с {starts[j]} до {lot.expires}, запас {lot.stock} шт., партий {len(lots)}",
                f"Риск остатка при минимальном кэшбэке {ref.expiry_probability:.0%}",
                f"Прогноз продаж {forecast.sales:.2f} шт., прибыль партии {money(forecast.profit)} ₽",
            ]
            if demand.days < 3:
                reasons.append("Неполная история, использован резервный темп")
            if not demand.known_category:
                reasons.append("Нет профиля категории, использован общий профиль")
            if ref.expiry_probability <= D(".10"):
                reasons.append(
                    "Вероятность распродажи от 90%, оставлен минимальный кэшбэк"
                )
            else:
                reasons.append("Совместный расчёт ожидаемой прибыли партий")
            result[i] = Decision(
                Recommendation(
                    status="fallback" if demand.days < 3 else "ok",
                    model=VERSION,
                    price=price,
                    saving=money(lot.base - price),
                    reasons=reasons,
                ),
                forecast,
                ref,
            )
    return [result[i] for i in range(len(supplies))]
