"""store-1. Независимые синтетические траектории SKU и общие потоки покупателей."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import product

import numpy as np

from app.experiment.world import RATES, TRIALS
from app.modules.pricing.demand import Market, Observation
from app.modules.pricing.risk import Evidence
from app.modules.pricing.risk_v2 import Supply

VERSION = "store-1"
SPLITS = {"dev": 1931, "validation": 3973}
# Категория, типичная активность, сезонная амплитуда и чувствительность в мире.
# Генератор не читает параметры или функцию отклика модели.
CATEGORIES = (
    ("Молочные продукты", 8.5, -0.07, 1.10),
    ("Хлеб", 9.5, -0.06, 0.90),
    ("Выпечка", 5.5, -0.12, 1.10),
    ("Мясо", 5.0, 0.13, 1.25),
    ("Овощи", 6.5, 0.22, 1.05),
    ("Фрукты", 7.5, 0.16, 1.05),
    ("Готовая еда", 6.5, -0.08, 1.20),
    ("Напитки", 8.0, 0.40, 0.90),
)
HOURS = (8, 13, 17)
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Episode:
    supplies: tuple[Supply, ...]
    market: Market


@dataclass(frozen=True)
class Streams:
    # Эти поля запрещено использовать для выбора ставок.
    regime: str
    days: tuple[date, ...]
    demand: np.ndarray  # период × поток × ставка, накопленное число покупателей
    refunds: tuple[np.ndarray, ...]  # для первых N покупок партии в каждом потоке


def _activity(day, summer):
    weekday = (0.90, 0.95, 0.97, 1.01, 1.12, 1.21, 0.94)[day.weekday()]
    return weekday * (1 - summer * np.cos((day.month - 1) * np.pi / 6))


def generate(split: str, index: int) -> tuple[Episode, Streams]:
    if split not in SPLITS or index < 0:
        raise ValueError("Нужны dev или validation и неотрицательный номер")
    return draw(SPLITS[split], index)


def draw(seed: int, index: int, *, continuation: int = 0) -> tuple[Episode, Streams]:
    """Независимая траектория. Сиды прежних опытов остаются в SPLITS."""
    episode, state, rng = _context(seed, index, continuation)
    return episode, _events(episode, state, rng)


@dataclass(frozen=True)
class _State:
    """Скрытые переменные мира. Используются только генератором наблюдений и событий."""

    pace: float
    summer: float
    regime: str
    shock: float
    slot_share: np.ndarray
    response: np.ndarray


def _context(seed, index, continuation=0):
    if continuation < 0:
        raise ValueError("Номер продолжения должен быть неотрицательным")
    rng = np.random.default_rng([seed, index, 0])
    future = np.random.default_rng([seed, index, 1 + continuation])
    label, typical, summer, sensitivity = CATEGORIES[rng.integers(len(CATEGORIES))]
    today = date(2027, 1, 1) + DAY * int(rng.integers(365))
    hour = int(rng.choice(HOURS))
    pace = typical * rng.uniform(0.35, 1.75)
    base = int(rng.integers(3, 19)) * 20
    history = tuple(
        Observation(
            today - DAY * k, int(rng.poisson(pace * _activity(today - DAY * k, summer)))
        )
        for k in range(
            1, 1 + int(rng.choice([0, 1, 2, 7, 14], p=[0.15, 0.05, 0.05, 0.35, 0.40]))
        )
    )
    lots = []
    end = int(rng.integers(0, 7))
    for j in range(1 + int(rng.random() < 0.55)):
        delay = int(rng.integers(0, min(2, end) + 1)) if j else 0
        expires = end + int(rng.integers(1, 6)) if j else end
        observed = 0 if j else min(3, len(history))
        lot = Evidence(
            base=D(base),
            cost=D(base * int(rng.integers(45, 86)) // 100),
            made=today if j else today - DAY * int(rng.integers(3, 15)),
            expires=today + DAY * expires,
            today=today,
            category=label,
            stock=int(rng.integers(4, 76)),
            sold=sum(row.sold for row in history[:observed]) if observed else None,
            observed=observed,
        )
        lots.append(Supply(lot, today + DAY * delay))
    episode = Episode(tuple(lots), Market(hour=hour, history=history))

    regime = str(future.choice(["low", "normal", "high"], p=[0.15, 0.70, 0.15]))
    shock = {"low": 0.40, "normal": 1.0, "high": 1.85}[regime]
    elasticity = sensitivity * future.uniform(0.7, 1.4)
    slot_share = future.dirichlet([18, 15, 25])
    thresholds = np.asarray(RATES) / future.uniform(55, 75)
    response = elasticity * 1.6 * (3 * thresholds**2 - 2 * thresholds**3)
    return episode, _State(pace, summer, regime, shock, slot_share, response), future


def _events(episode, state, future):
    lots = episode.supplies
    today, hour = lots[0].lot.today, episode.market.hour
    days, means = [], []
    for offset in range((lots[-1].lot.expires - today).days + 1):
        day = today + DAY * offset
        for slot, portion in zip(HOURS, state.slot_share, strict=True):
            if offset or slot >= hour:
                days.append(day)
                means.append(
                    state.pace * _activity(day, state.summer) * portion * state.shock
                )

    # Независимые когорты по минимальной выгоде. При большей ставке сохраняются
    # все ранее готовые купить люди. Одни и те же события для любого плана.
    increments = np.diff(state.response, prepend=-1.0)
    traffic = np.asarray(means)[:, None] * future.lognormal(
        -0.02, 0.2, (len(days), TRIALS)
    )
    demand = future.poisson(traffic[:, :, None] * increments).cumsum(axis=2)
    refunds = []
    for supply in lots:
        returned = future.binomial(
            1, future.uniform(0.005, 0.04), (TRIALS, supply.lot.stock)
        )
        refunds.append(np.pad(returned.cumsum(axis=1), ((0, 0), (1, 0))))
    return Streams(state.regime, tuple(days), demand, tuple(refunds))


@dataclass(frozen=True)
class Ledger:
    # Все денежные суммы в целых рублях. Строка соответствует одному плану.
    rates: np.ndarray
    gross: np.ndarray  # продажи в штуках до возвратов, сумма по потокам
    returned: np.ndarray
    expired: np.ndarray
    expiry_events: np.ndarray  # число потоков с остатком к концу срока
    revenue: np.ndarray  # выручка после выплаты и возвратов, по партиям
    benefit: np.ndarray  # выгода покупателя
    profit: np.ndarray  # за вычетом закупки всех партий
    best: int

    def index(self, rates):
        return int(
            np.ravel_multi_index(
                tuple(RATES.index(r) for r in rates), (len(RATES),) * len(rates)
            )
        )


def play(episode: Episode, streams: Streams) -> Ledger:
    """Одновременно разыгрываем все допустимые планы одной или двух партий."""
    lots = episode.supplies
    if not 1 <= len(lots) <= 2 or len({s.lot.base for s in lots}) != 1:
        raise ValueError("Для эталона нужны одна или две партии с общей базой")
    base = int(lots[0].lot.base)
    if (
        base <= 0
        or base % 20
        or base != lots[0].lot.base
        or any(int(s.lot.cost) != s.lot.cost for s in lots)
    ):
        raise ValueError("В опыте P3 нужны целые рубли и база, кратная 20")
    indices = np.array(list(product(range(len(RATES)), repeat=len(lots))))
    rates = np.asarray(RATES)[indices]
    stock = np.array([s.lot.stock for s in lots], dtype=np.int64)
    left = np.broadcast_to(stock, (len(indices), TRIALS, len(lots))).copy()
    # Сначала покупают клиенты с меньшим порогом выгоды. Каждый берёт одну
    # упаковку по минимальной эффективной цене, при равенстве — ближайший срок.
    expiry_order = sorted(range(len(lots)), key=lambda j: lots[j].lot.expires)
    priority = np.asarray(expiry_order)[
        np.argsort(-rates[:, expiry_order], axis=1, kind="stable")
    ]
    for day, demand in zip(streams.days, streams.demand, strict=True):
        used = np.zeros((len(indices), TRIALS), dtype=np.int64)
        for rank in range(len(lots)):
            for j, supply in enumerate(lots):
                if (
                    not (supply.arrival or supply.lot.today)
                    <= day
                    <= supply.lot.expires
                ):
                    continue
                rows = priority[:, rank] == j
                buyers = demand.T[indices[rows, j]]
                sold = np.minimum(left[rows, :, j], np.maximum(0, buyers - used[rows]))
                left[rows, :, j] -= sold
                used[rows] += sold
    purchases = stock - left
    gross = purchases.sum(axis=1)
    returned = np.stack(
        [
            refunds[np.arange(TRIALS), purchases[:, :, j]].sum(axis=1)
            for j, refunds in enumerate(streams.refunds)
        ],
        axis=1,
    )
    expired = left.sum(axis=1)
    net = gross - returned
    benefit = net * (base * rates // 100)
    revenue = net * base - benefit
    cost = sum(int(s.lot.cost) * s.lot.stock for s in lots) * TRIALS
    profit = revenue.sum(axis=1) - cost
    best = int(
        np.lexsort((rates.sum(axis=1), benefit.sum(axis=1), -net.sum(axis=1), -profit))[
            0
        ]
    )
    return Ledger(
        rates,
        gross,
        returned,
        expired,
        (left > 0).sum(axis=1),
        revenue,
        benefit,
        profit,
        best,
    )
