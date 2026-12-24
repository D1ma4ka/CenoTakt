"""Календарь по истории SKU и совместная оценка отклика трёх групп продаж."""

import argparse
import json
from dataclasses import dataclass, replace
from math import cos, pi
from pathlib import Path

import numpy as np

from app.experiment.panel_pricing import describe
from app.modules.pricing.demand import category

VERSION = "precision-1"
DAYS = 28 * 8
MONTH = np.array([cos(m * pi / 6) for m in range(12)])


def fit_calendar(history):
    """Фактор дня недели и годовая гармоника по категориям, взвешенные экспозицией."""
    weekday = np.ones(7)
    seasonal = {}
    for _ in range(8):
        total, exposure = np.zeros(7), np.zeros(7)
        for key, counts in history.items():
            sales, expected = counts
            base = expected * weekday
            x = MONTH[:, None]
            slope = ((sales - base) * x).sum() / (base * x**2).sum()
            seasonal[key] = float(np.clip(slope, -0.8, 0.8))
            total += sales.sum(axis=0)
            exposure += (expected * (1 + seasonal[key] * x)).sum(axis=0)
        weekday = total / exposure
    return {
        key: ((1 + slope * MONTH[:, None]) * weekday).tolist()
        for key, slope in seasonal.items()
    }


def fit_prior(counts, scale):
    """Распределение силы и формы отклика. Общая шкала нормирована по категориям."""
    # Для монотонной кубической кривой с нулевой производной в нуле и
    # неположительным кубическим членом отношение подъёмов лежит в [0.36, 0.648].
    strength, shape = np.meshgrid(
        np.linspace(0.25, 1.95, 56), np.linspace(0.36, 0.648, 33)
    )
    grid = np.column_stack([(strength * shape).ravel(), strength.ravel()])
    likelihood = []
    for key, rows in counts.items():
        relative = 1 + grid * scale[key]
        probs = np.column_stack([np.ones(len(grid)), relative])
        log_p = np.log(probs / probs.sum(axis=1, keepdims=True))
        score = np.asarray(rows) @ log_p.T
        likelihood.append(np.exp(score - score.max(axis=1, keepdims=True)))
    a = np.vstack(likelihood)
    weights = np.full(len(grid), 1 / len(grid))
    # EM для смеси мультиномиальных распределений, с фиксированной сеткой.
    for _ in range(40):
        weights *= (1 / (a @ weights)) @ a / len(a)
    return {"grid": grid.tolist(), "weights": weights.tolist(), "scale": scale}


def collect():
    from app.experiment.precision_world import SPLITS, sample

    history, counts = {}, {}
    observations = []
    for i in range(SPLITS["calendar"][1]):
        ep, panel, streams = sample("calendar", i)
        key = category(ep.supplies[0].lot.category)
        totals = panel.sales.sum(axis=1)
        counts.setdefault(key, []).append(totals)
        table = history.setdefault(key, np.zeros((2, 12, 7)))
        for row in ep.market.history:
            table[:, row.day.month - 1, row.day.weekday()] += [
                row.sold,
                totals[0] / DAYS,
            ]
        observations.append((ep, panel, streams.demand[:, :, 0].sum(axis=0).mean()))
    scale = {}
    for key, rows in counts.items():
        base, _, full = np.sum(rows, axis=0)
        scale[key] = float(full / base - 1)
    return fit_calendar(history), fit_prior(counts, scale), observations


@dataclass
class Parameters:
    calendar: dict
    lifts: dict
    log_ratios: dict
    exposure: dict
    log_weights: np.ndarray
    thresholds: np.ndarray
    traffic: np.ndarray


def parameters(data):
    if data["version"] != VERSION:
        raise ValueError("Несовместимая версия оценки спроса")
    prior = data["prior"]
    lifts = {k: np.asarray(prior["grid"]) * v for k, v in prior["scale"].items()}
    return Parameters(
        {k: np.asarray(v) for k, v in data["calendar"].items()},
        lifts,
        {k: np.log1p(v) for k, v in lifts.items()},
        {k: DAYS * (3 + v.sum(axis=1)) for k, v in lifts.items()},
        np.log(np.maximum(prior["weights"], np.finfo(float).tiny)),
        np.asarray(data["thresholds"]),
        np.asarray(data["traffic"]),
    )


def context(ep, panel, params, *, remaining_first=1.0):
    if panel is None or panel.store_days != DAYS or not ep.supplies:
        raise ValueError("Нужны 224 магазино-дня на ставку и измеренный трафик")
    key = category(ep.supplies[0].lot.category)
    if key not in params.calendar:
        raise ValueError("Нет обученной категории")
    calendar = params.calendar[key]

    def multiplier(day, _=None):
        return calendar[day.month - 1, day.weekday()]

    ctx = describe(ep, panel, calendar_fn=multiplier, remaining_first=remaining_first)
    if panel.visitors_before <= 0 or ctx.volume.sum() <= 0:
        raise ValueError("Недостаточно наблюдений трафика")
    history = [
        row
        for row in ep.market.history
        if row.day < ep.supplies[0].lot.today and not row.sold_out and row.rate == 0
    ]
    totals = panel.sales.sum(axis=1)
    n = int(totals.sum()) + sum(row.sold for row in history)
    exposure = params.exposure[key] + sum(multiplier(row.day) for row in history)
    # Общий темп интегрирован с априорной плотностью 1 / темп.
    # Темп при фиксированной гипотезе отклика имеет среднее n / exposure.
    score = (
        params.log_weights + params.log_ratios[key] @ totals[1:] - n * np.log(exposure)
    )
    mass = np.exp(score - score.max())
    posterior = mass / exposure
    lifts = posterior @ params.lifts[key] / posterior.sum()
    ratio = panel.visitors_before / panel.visitors_reference
    traffic = params.traffic[np.searchsorted(params.thresholds, ratio)]
    daily = float(traffic * n * posterior.sum() / mass.sum())
    if not np.isfinite(daily) or daily <= 0:
        raise ValueError("Не удалось оценить спрос")
    return replace(
        ctx, daily=daily, lifts=lifts, volume=ctx.volume * (daily / ctx.daily)
    )


def fit(path):
    from sklearn.tree import DecisionTreeRegressor

    from app.experiment.training import write_json

    calendar, prior, observations = collect()
    data = {
        "version": VERSION,
        "calendar": calendar,
        "prior": prior,
        "thresholds": [],
        "traffic": [1.0],
    }
    params = parameters(data)
    visitors, targets, volume = [], [], []
    for ep, panel, actual in observations:
        expected = context(ep, panel, params).volume.sum()
        visitors.append(panel.visitors_before / panel.visitors_reference)
        targets.append(actual / expected)
        volume.append(expected)
    tree = DecisionTreeRegressor(
        max_leaf_nodes=3, min_samples_leaf=300, random_state=42
    )
    tree.fit(np.array(visitors)[:, None], targets, sample_weight=volume)
    thresholds = np.sort(tree.tree_.threshold[tree.tree_.children_left != -1])
    data["thresholds"] = thresholds.tolist()
    data["traffic"] = tree.predict(np.r_[0, thresholds + 1e-4][:, None]).tolist()
    write_json(path, data)
    print("Трафик", data["traffic"])


def load(path):
    return parameters(json.loads(path.read_text()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fit(args.out)
