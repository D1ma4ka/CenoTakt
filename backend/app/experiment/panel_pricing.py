"""Прогноз продаж с панелью предыдущих акций. Отдельная модель для store-1."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import numpy as np
from scipy.special import ndtri
from scipy.stats import qmc

from app.experiment.store_world import HOURS
from app.experiment.world import RATES
from app.modules.pricing.demand import PROFILES, calendar, category
from app.modules.pricing.risk import blocked, options

DAY = timedelta(days=1)
RATE = np.array(RATES)
GRID = RATE / 50
SCALE = 10000  # количество в десятитысячных долях упаковки
PLANS = np.indices((len(RATE), len(RATE))).reshape(2, -1)
# Общие сценарии для сравнения планов. Независимы от потоков магазина.
Z = ndtri(qmc.Sobol(d=3, seed=483).random_base2(7)).T


@dataclass(frozen=True)
class Context:
    volume: np.ndarray  # ожидаемые покупатели без акции в трёх последовательных окнах
    variance: np.ndarray  # сумма квадратов долей периодов в каждом окне
    shares: np.ndarray
    lifts: np.ndarray
    daily: float
    stocks: tuple[int, ...]
    base: int


def describe(ep, panel, *, calendar_fn=calendar, remaining_first=1.0):
    lots = [s.lot for s in ep.supplies]
    if len(lots) not in (1, 2) or len({lot.base for lot in lots}) != 1:
        raise ValueError("Нужны одна или две партии одного SKU")
    it = lots[0]
    day = it.today
    start = ep.supplies[-1].arrival or day
    if (
        it.base <= 0
        or it.base % 20
        or category(it.category) not in PROFILES
        or (ep.supplies[0].arrival or day) != day
        or any(
            blocked(lot)
            or lot.today != day
            or lot.category != it.category
            or options(lot) != [it.base * (100 - r) / 100 for r in RATES]
            for lot in lots
        )
        or (len(lots) == 2 and not day <= start <= it.expires < lots[1].expires)
        or ep.market.hour not in HOURS
        or ep.market.store_share != 1
        or ep.market.return_rate != Decimal("0.02")
        or ep.market.disposal != 0
    ):
        raise ValueError("Условия вне эксперимента store-1")
    if (
        panel is None
        or panel.sales.shape != (3, 3)
        or not np.issubdtype(panel.sales.dtype, np.integer)
        or not np.isfinite(panel.sales).all()
        or np.any(panel.sales < 0)
        or not all(
            isinstance(v, int)
            for v in (panel.store_days, panel.visitors_reference, panel.visitors_before)
        )
        or panel.store_days < 1
        or panel.visitors_reference < 1
        or panel.visitors_before < 0
        or panel.sales[0].sum() <= 0
    ):
        raise ValueError("Некорректная история акций или посещений")
    totals = panel.sales.sum(axis=1)
    shares = panel.sales.sum(axis=0) / totals.sum()
    daily = (
        totals[0] / panel.store_days * panel.visitors_before / panel.visitors_reference
    )
    lifts = totals[1:] / totals[0] - 1
    summer = PROFILES[category(it.category)][2]
    exposure = np.zeros(3)
    squares = np.zeros(3)
    while day <= lots[-1].expires:
        j = 0 if len(lots) == 1 or day < start else (1 if day <= it.expires else 2)
        portion = shares[HOURS.index(ep.market.hour) :] if day == it.today else shares
        weights = portion * float(calendar_fn(day, summer))
        if day == it.today:
            weights[0] *= remaining_first
        exposure[j] += weights.sum()
        squares[j] += weights @ weights
        day += DAY
    return Context(
        daily * exposure,
        squares / np.maximum(exposure, 1e-8) ** 2,
        shares,
        lifts,
        float(daily),
        tuple(lot.stock for lot in lots),
        int(it.base),
    )


def curve(ctx):
    """Гладкий отклик по 0, 30 и 50%. Производная в нуле равна нулю."""
    a, b = ctx.lifts
    quadratic = (a - 0.6**3 * b) / (0.6**2 - 0.6**3)
    return 1 + quadratic * GRID**2 + (b - quadratic) * GRID**3


def monotone(values):
    if values.shape != (len(RATE),) or not np.isfinite(values).all():
        raise ValueError("Недопустимый прогноз")
    return np.maximum.accumulate(np.maximum(0, values))


def potential(ctx, factor):
    # Приближение распределения числа покупателей в окне с поправкой на асимметрию.
    mean = ctx.volume[:, None, None] * monotone(factor)[None, :, None]
    var = mean + mean**2 * (0.04 * ctx.variance[:, None, None] + 0.001)
    z = Z[:, None, :]
    count = mean + np.sqrt(var) * z + (z * z - 1) / 6
    count = np.maximum(0, count)
    count *= mean / np.maximum(count.mean(axis=2, keepdims=True), 1e-8)
    return np.maximum.accumulate(count, axis=1)


@dataclass(frozen=True)
class Plans:
    # По одному варианту на каждую допустимую комбинацию ставок.
    rates: np.ndarray
    sales: np.ndarray
    revenue: np.ndarray  # целые рубли с общим знаменателем SCALE × число сценариев
    order: np.ndarray
    scenarios: np.ndarray | None = None

    def rates_at(self, i):
        return tuple(self.rates[i].tolist())

    def index(self, rates):
        return int(
            np.ravel_multi_index(
                tuple(RATES.index(r) for r in rates), (len(RATES),) * len(rates)
            )
        )


def optimize(ctx, factor, *, keep_scenarios=False):
    early, shared, late = potential(ctx, factor)
    first = np.minimum(ctx.stocks[0], early)
    if len(ctx.stocks) == 1:
        rates = RATE[:, None]
        sales = first[:, None, :]
    else:
        i, j = PLANS
        rates = RATE[PLANS.T]
        sold_a = first[i]
        capacity = ctx.stocks[0] - sold_a
        # Доступный поток общей части горизонта переходит к другой партии,
        # когда выгодная закончилась. При равной ставке приоритет ранней.
        priority = i >= j
        high = shared[np.maximum(i, j)]
        low = shared[np.minimum(i, j)]
        room = np.where(priority[:, None], capacity, ctx.stocks[1])
        taken = np.minimum(room, high)
        fraction = taken / np.maximum(high, 1e-8)
        spill = np.maximum(
            0, low * (1 - fraction) - 0.5 * ctx.variance[1] * (high - low)
        )
        spill = np.where(room == 0, low, spill)
        sold_a = sold_a + np.minimum(
            capacity, np.where(priority[:, None], taken, spill)
        )
        sold_b = np.minimum(
            ctx.stocks[1], late[j] + np.where(priority[:, None], spill, taken)
        )
        sales = np.stack([sold_a, sold_b], axis=1)
    counts = np.rint(sales * SCALE).astype(np.int64).sum(axis=2)
    payout = (counts * (rates * ctx.base // 100)).sum(axis=1)
    # Стоимость всего запаса и доля возвратов не зависят от ставки.
    revenue = counts.sum(axis=1) * ctx.base - payout
    order = np.lexsort((rates.sum(axis=1), payout, -counts.sum(axis=1), -revenue))
    return Plans(
        rates,
        counts / (SCALE * Z.shape[1]),
        revenue,
        order,
        sales if keep_scenarios else None,
    )
