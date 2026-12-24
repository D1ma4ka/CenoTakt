"""Экспериментальный прогноз потока и совместный выбор ставок для мира store-1."""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise, product

import numpy as np

from app.experiment.store_world import Episode, draw
from app.experiment.training import FACTORIES, fit, load, write_json
from app.experiment.world import RATES
from app.modules.pricing.demand import calendar, estimate, remaining
from app.modules.pricing.risk import blocked, options

TASK = "cashback-store1-v2"
SAMPLES = {
    "train": (71003, 8000),
    "calibration": (71009, 1000),
    "validation": (71011, 600),
    "test": (71023, 1200),
}
FEATURES = (
    "daily",
    "days",
    "elasticity",
    "month_cos",
    "length",
    "history",
    "hour",
    "rate_sq",
    "rate_cube",
    "elastic_sq",
    "elastic_cube",
    "cashback",
)
DAY = timedelta(days=1)
RATE = np.array(RATES) / 100
SCALE = 10000  # дискретизация ожидаемого количества, доли упаковки
LEVELS = (np.arange(21) + 0.5) / 21
VOLUME_BINS = (10, 30)


@dataclass(frozen=True)
class Window:
    start: date
    stop: date
    active: tuple[int, ...]
    volume: float
    x: np.ndarray


def windows(episode: Episode):
    """Только сведения, доступные до прихода покупателей."""
    lots = [s.lot for s in episode.supplies]
    market = episode.market
    demand = estimate(lots, market)
    if demand.days < 3:
        return []
    today = lots[0].today
    starts = [s.arrival or today for s in episode.supplies]
    stops = [lot.expires + DAY for lot in lots]
    result = []
    for a, b in pairwise(sorted(set(starts + stops))):
        active = tuple(i for i in range(len(lots)) if starts[i] <= a < stops[i])
        if not active:
            continue
        days = (b - a).days
        exposure = sum(
            calendar(a + DAY * k, demand.summer)
            * (remaining(market.hour) if a + DAY * k == today else 1)
            for k in range(days)
        )
        volume = float(demand.daily * exposure)
        if volume <= 0:
            return []
        sensitivity = float(demand.elasticity)
        context = [
            float(demand.daily),
            float(exposure),
            sensitivity,
            np.cos((a.month - 1) * np.pi / 6),
            days,
            demand.days,
            market.hour,
        ]
        x = np.column_stack(
            [
                np.tile(context, (len(RATES), 1)),
                RATE**2,
                RATE**3,
                sensitivity * RATE**2,
                sensitivity * RATE**3,
                RATE,
            ]
        )
        result.append(Window(a, b, active, volume, x))
    return result


def examples(split):
    """Нецензурированный поток симулятора используется только для меток."""
    if split not in ("train", "calibration"):
        raise ValueError("Разбиение закрыто для обучения")
    seed, count = SAMPLES[split]
    rows, targets, volumes = [], [], []
    used = 0
    for i in range(count):
        episode, streams = draw(seed, i)
        segments = windows(episode)
        if segments:
            used += 1
        for w in segments:
            inside = [w.start <= d < w.stop for d in streams.days]
            buyers = streams.demand[inside].sum(axis=0) / w.volume
            rows.append(w.x)
            volumes.append(w.volume)
            targets.append(buyers.mean(axis=0) if split == "train" else buyers)
    return np.vstack(rows), np.array(targets), used, np.array(volumes)


def train(folder):
    x, y, n, _ = examples("train")
    cx, cy, m, volumes = examples("calibration")
    groups = np.digitize(volumes, VOLUME_BINS)
    calibration = {}
    for key in FACTORIES:
        print("store-1", key, len(x), flush=True)
        weights = fit(folder, TASK, FEATURES, key, x, y.ravel(), regularize=True)
        predicted = weights.predict(cx).reshape(-1, 1, len(RATES))
        ratios = cy / np.maximum(predicted, 0.05)
        calibration[key] = [
            np.quantile(ratios[groups == g], LEVELS, axis=(0, 1)).tolist()
            for g in range(len(VOLUME_BINS) + 1)
        ]
    write_json(
        folder / "calibration.json",
        {
            "train_episodes": n,
            "calibration_episodes": m,
            "train_rows": len(x),
            "calibration_rows": len(cx),
            "volume_bins": VOLUME_BINS,
            "calibration_windows": np.bincount(groups).tolist(),
            "ratios": calibration,
        },
    )


def load_all(folder):
    ratios = json.loads((folder / "calibration.json").read_text())["ratios"]
    return {
        key: (load(folder, key, TASK, FEATURES), np.array(ratios[key]))
        for key in FACTORIES
    }


def forecast(segments, weights, ratios):
    """Один ранг спроса для всех окон, монотонный поток по ставкам."""
    factors = weights.predict(np.vstack([w.x for w in segments])).reshape(
        -1, len(RATES)
    )
    volumes = np.array([w.volume for w in segments])
    scenarios = ratios[np.digitize(volumes, VOLUME_BINS)]
    flow = volumes[:, None, None] * factors[:, None, :] * scenarios
    if not np.isfinite(flow).all() or (flow < 0).any():
        raise ValueError("Недопустимый прогноз")
    return np.rint(np.maximum.accumulate(flow, axis=2) * SCALE).astype(np.int64)


@dataclass(frozen=True)
class Plan:
    rates: tuple[int, ...]
    sales: np.ndarray
    expiry: np.ndarray


def optimize(episode, segments, flows):
    """Перебор допустимых планов 1–2 партий в условиях store-1."""
    lots = [s.lot for s in episode.supplies]
    if (
        len(lots) not in (1, 2)
        or not segments
        or len({lot.base for lot in lots}) != 1
        or episode.market.store_share != 1
        or episode.market.disposal != 0
        or episode.market.return_rate != Decimal("0.02")
    ):
        raise ValueError("Вход вне условий store-1")
    base = int(lots[0].base)
    if base != lots[0].base or base % 20 or any(blocked(lot) for lot in lots):
        raise ValueError("Недопустимые параметры партий")
    grids = []
    for lot in lots:
        allowed = set(options(lot))
        grid = [i for i, r in enumerate(RATES) if base - base * r // 100 in allowed]
        if not grid:
            raise ValueError("Нет ставки на сетке store-1")
        grids.append(grid)
    indices = np.array(list(product(*grids)))
    rates = np.array(RATES)[indices]
    stock = np.array([lot.stock for lot in lots]) * SCALE
    left = np.broadcast_to(stock, (len(indices), flows.shape[1], len(lots))).copy()
    priority = sorted(range(len(lots)), key=lambda i: lots[i].expires)
    order = np.array(priority)[np.argsort(-rates[:, priority], axis=1, kind="stable")]
    for w, flow in zip(segments, flows, strict=True):
        used = np.zeros(left.shape[:2], dtype=np.int64)
        for rank in range(len(lots)):
            for j in w.active:
                rows = order[:, rank] == j
                available = np.maximum(0, flow.T[indices[rows, j]] - used[rows])
                sold = np.minimum(left[rows, :, j], available)
                left[rows, :, j] -= sold
                used[rows] += sold
    sold = (stock - left).sum(axis=1)
    # Покупка всего запаса постоянна, множитель после возвратов 0,98 общий.
    # Цена и выплата в целых рублях. Все планы имеют один знаменатель.
    cashback = (sold * (base * rates // 100)).sum(axis=1)
    revenue = sold.sum(axis=1) * base - cashback
    best = np.lexsort((rates.sum(axis=1), cashback, -sold.sum(axis=1), -revenue))[0]
    return Plan(
        tuple(int(r) for r in rates[best]),
        sold[best] / (flows.shape[1] * SCALE),
        (left[best] > 0).mean(axis=0),
    )
