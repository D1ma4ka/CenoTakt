"""Подбор кэшбэка по оставшемуся спросу на один SKU в каталоге."""

from dataclasses import dataclass, replace
from decimal import Decimal as D

import numpy as np

from app.experiment import panel_pricing as pricing
from app.experiment.observed_world import Panel
from app.experiment.precision_context import context
from app.experiment.store_world import HOURS, Episode
from app.experiment.world import RATES
from app.modules.pricing import adaptive
from app.modules.pricing.demand import Market, Observation, category
from app.modules.pricing.engine import discount, money
from app.modules.pricing.release import Release
from app.modules.pricing.response import corrected_curve, demand_x
from app.modules.pricing.risk import Evidence, Recommendation, blocked, options
from app.modules.pricing.risk_v2 import Supply
from app.schemas.demand import DemandInput

POLICY = "intraday-1"
# Сила априорного прогноза в эквивалентных покупках. Параметр прототипа.
PRIOR_UNITS = 6


@dataclass(frozen=True)
class Observations:
    history: tuple[Observation, ...] = ()
    # Число покупок за сегодня по доле кэшбэка, продажи за вычетом отмен.
    today: tuple[tuple[D, int], ...] = ()


@dataclass(frozen=True)
class Advice:
    recommendation: Recommendation
    forecast: dict
    feedback: float | None
    policy: str = POLICY


def eligible(lots):
    if not 1 <= len(lots) <= 2 or any(blocked(x) for x in lots):
        return False
    first, last = lots[0], lots[-1]
    return (
        first.base == last.base
        and first.base >= 1
        and (first.expires - first.today).days <= 6
        and (len(lots) == 1 or 1 <= (last.expires - first.expires).days <= 5)
        and all(
            x.stock <= 75 and x.category == first.category and x.today == first.today
            for x in lots
        )
    )


def remaining(hour):
    # Обновляем долю незавершённого интервала на границе часа.
    hour = min(max(hour, 8), 21)
    index = max(i for i, start in enumerate(HOURS) if start <= hour)
    start, end = HOURS[index], (*HOURS, 22)[index + 1]
    return index, (end - hour) / (end - start)


@dataclass(frozen=True)
class Estimate:
    ctx: pricing.Context
    factor: np.ndarray
    market: Market
    expected: float
    band: int


def adjust(
    ctx,
    factor,
    sales,
    expected,
    *,
    traffic: adaptive.TrafficModel | None = None,
    band=None,
):
    # Покупки при разных ставках приводим к спросу без акции.
    if expected <= 0 or any(q < 0 or not 0 <= rate <= D("0.5") for rate, q in sales):
        return ctx, None
    observed = sum(q / np.interp(float(rate) * 100, RATES, factor) for rate, q in sales)
    if traffic is None:
        ratio = float(
            np.clip((PRIOR_UNITS + observed) / (PRIOR_UNITS + expected), 0.5, 2.0)
        )
    else:
        ratio = traffic.correction(band, expected, observed)
    return replace(ctx, volume=ctx.volume * ratio), ratio


def best_plan(lots, plans):
    # Учебная сетка выражена в процентах. План магазина и цена с копейками
    # применяются здесь до выбора максимума. Общий знаменатель можно сократить.
    base = int(lots[0].base * 100)
    prices = np.array([int(money(discount(lots[0].base, D(r))) * 100) for r in RATES])
    by_rate = prices[plans.rates // 5]
    feasible = np.ones(len(plans.rates), dtype=bool)
    for j, lot in enumerate(lots):
        permitted = [int(price * 100) for price in options(lot)]
        feasible &= np.isin(by_rate[:, j], permitted)
    indices = np.flatnonzero(feasible)
    if not len(indices):
        raise ValueError("Нет ставки на сетке в границах плана")
    units = np.rint(plans.sales * (pricing.SCALE * pricing.Z.shape[1])).astype(np.int64)
    revenue = (units * by_rate).sum(axis=1)
    payout = (units * (base - by_rate)).sum(axis=1)

    def key(i):
        return (-revenue[i], -units[i].sum(), payout[i], plans.rates[i].sum())

    best = min(indices, key=key)
    return best, tuple(money(D(int(v)) / 100) for v in by_rate[best])


def forecast(lot, price, sales, scenarios, returns):
    units = D(str(sales))
    net = units * (1 - returns)
    low, high = np.quantile(scenarios, [0.1, 0.9])
    return {
        "sales": money(units),
        "sales_p10": money(D(str(low))),
        "sales_p90": money(D(str(high))),
        "waste": money(D(lot.stock) - net),
        "cashback": money((lot.base - price) * net),
        "profit": money(price * net - lot.cost * lot.stock),
    }


def prepare(
    lots: list[Evidence],
    signal: DemandInput,
    observations: Observations,
    release: Release,
    hour: int,
):
    if not eligible(lots) or signal.day != lots[0].today:
        raise ValueError("Партии или данные вне области применения")
    slot, left = remaining(hour)
    market = Market(hour=HOURS[slot], history=observations.history)
    # Прогноз обучен на относительных ставках. Нормируем базу до 100 для
    # построения кривой спроса, затем считаем реальные суммы в best_plan.
    supplies = tuple(
        Supply(
            replace(lot, base=D(100), floor=D(".01"), ceiling=D(100), cap=D(50)),
            lot.today,
        )
        for lot in lots
    )
    panel = Panel(
        np.array([signal.sales_0, signal.sales_30, signal.sales_50], dtype=np.int64),
        signal.store_days,
        signal.visitors_before,
        signal.visitors_reference,
    )
    ctx = context(
        Episode(supplies, market), panel, release.context, remaining_first=left
    )
    factor = pricing.monotone(
        corrected_curve(pricing.curve(ctx), release.model.predict(demand_x(ctx)))
    )
    today = lots[0].today
    calendar = release.context.calendar[category(lots[0].category)]
    elapsed = ctx.shares[:slot].sum() + ctx.shares[slot] * (1 - left)
    expected = ctx.daily * calendar[today.month - 1, today.weekday()] * elapsed
    ratio = signal.visitors_before / signal.visitors_reference
    band = int(np.searchsorted(release.context.thresholds, ratio))
    return Estimate(ctx, factor, market, expected, band)


def reprice(estimate, sales, *, traffic=None, keep_scenarios=False):
    ctx, factor = estimate.ctx, estimate.factor
    feedback = None
    if sales is not None:
        ctx, feedback = adjust(
            ctx, factor, sales, estimate.expected, traffic=traffic, band=estimate.band
        )
    return pricing.optimize(ctx, factor, keep_scenarios=keep_scenarios), feedback


def recommend(
    lots: list[Evidence],
    signal: DemandInput,
    observations: Observations,
    release: Release,
    hour: int,
    *,
    traffic: adaptive.TrafficModel | None = None,
):
    estimate = prepare(lots, signal, observations, release, hour)
    market = estimate.market
    if traffic is not None:
        if traffic.release != release.version:
            raise ValueError("Калибровка не соответствует выпуску MLP")
        if len(lots) != 1 or lots[0].today != lots[0].expires or not 13 <= hour < 22:
            traffic = None
    plans, feedback = reprice(
        estimate,
        observations.today if signal.track_from_open else None,
        traffic=traffic,
        keep_scenarios=True,
    )
    best, prices = best_plan(lots, plans)
    baseline = plans.index((0,) * len(lots))
    result = []
    for j, (lot, price) in enumerate(zip(lots, prices, strict=True)):
        estimates = forecast(
            lot,
            price,
            plans.sales[best, j],
            plans.scenarios[best, j],
            market.return_rate,
        )
        # Одна общая альтернатива для всех конкурирующих партий товара.
        units = D(str(plans.sales[baseline, j]))
        estimates["without_cashback"] = {
            "sales": money(units),
            "profit": money(
                lot.base * units * (1 - market.return_rate) - lot.cost * lot.stock
            ),
        }
        reasons = [
            f"Остаток {lot.stock} шт., прогноз продаж {estimates['sales']} шт.",
            "Совместный расчёт двух партий"
            if len(lots) == 2
            else "Расчёт одной партии",
        ]
        if feedback is not None:
            if traffic is not None:
                reasons.append(
                    f"Поправка по трафику и продажам с открытия ×{feedback:.2f}"
                )
            else:
                reasons.append(f"Поправка по продажам с открытия ×{feedback:.2f}")
        result.append(
            Advice(
                Recommendation(
                    status="ok",
                    model=release.version,
                    price=price,
                    saving=money(lot.base - price),
                    reasons=reasons,
                ),
                estimates,
                feedback,
                adaptive.POLICY
                if traffic is not None and feedback is not None
                else POLICY,
            )
        )
    return result
