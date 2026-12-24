"""Калибровка трафика и отклика на акцию при фиксированной панели на 24 магазина."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from catboost import CatBoostClassifier
from sklearn.tree import DecisionTreeRegressor

from app.experiment import panel_models as old
from app.experiment import training
from app.experiment.observed_world import _observe
from app.experiment.panel_pricing import GRID, RATE, curve, describe, optimize
from app.experiment.panel_size import subset
from app.experiment.store_world import _context, _events, play
from app.modules.pricing.demand import category

VERSION = "calibrated-1"
SPLITS = {
    "calibration": (102101, 8000),
    "demand": (102107, 16000),
    "policy": (102119, 16000),
    "validation": (102137, 1200),
    "test": (102149, 4800),
    "stress": (102161, 600),
}
FEATURES = old.FEATURES + (
    "uncertainty",
    "curvature",
    "uncertainty_rate",
    "uncertainty_curve",
)
POLICY_FEATURES = old.POLICY_FEATURES + ("traffic", "precision", "rate_margin")


def sample(split, index, *, new_events=None):
    seed, n = SPLITS[split]
    if not 0 <= index < n:
        raise ValueError("Номер вне разбиения")
    ep, state, future = _context(seed, index)
    full = _observe(
        state, np.random.default_rng([seed, index, 50001]), shift=split == "stress"
    )
    panel = subset(full, index, 8, seed=seed + 1000)
    if new_events is not None:
        future = np.random.default_rng([seed, index, 50002, new_events])
    return ep, panel, _events(ep, state, future)


def noise(lifts, total):
    """Дельта-метод для двух отношений с общим пуассоновским знаменателем."""
    ratio = 1 + lifts
    return (np.diag(ratio) + np.outer(ratio, ratio)) / total


def estimate_prior(values):
    mean = np.mean([v[0] for v in values], axis=0)
    variance = np.cov([v[0] for v in values], rowvar=False) - np.mean(
        [v[1] for v in values], axis=0
    )
    eig, q = np.linalg.eigh(variance)
    return {"mean": mean.tolist(), "cov": ((q * np.maximum(eig, 1e-5)) @ q.T).tolist()}


def calibrate(folder):
    # Обучаем по наблюдавшемуся потоку без акции, без метки режима симулятора.
    visits, ratios, volume = [], [], []
    groups = {}
    for i in range(SPLITS["calibration"][1]):
        ep, panel, s = sample("calibration", i)
        ctx = describe(ep, panel)
        ratio = panel.visitors_before / panel.visitors_reference
        expected = ctx.volume.sum() / ratio
        visits.append(ratio)
        volume.append(expected)
        ratios.append(s.demand[:, :, 0].sum(axis=0).mean() / expected)
        key = category(ep.supplies[0].lot.category)
        total = panel.sales[0].sum()
        groups.setdefault(key, []).append((ctx.lifts, noise(ctx.lifts, total)))
    tree = DecisionTreeRegressor(
        max_leaf_nodes=3, min_samples_leaf=300, random_state=42
    )
    tree.fit(np.array(visits)[:, None], ratios, sample_weight=volume)
    thresholds = np.sort(tree.tree_.threshold[tree.tree_.children_left != -1])
    points = np.r_[0, thresholds + 1e-4]
    data = {
        "version": VERSION,
        "thresholds": thresholds.tolist(),
        "traffic": tree.predict(points[:, None]).tolist(),
        "priors": {k: estimate_prior(v) for k, v in groups.items()},
    }
    training.write_json(folder / "calibration.json", data)
    return data


def calibrated_context(ep, panel, data):
    if panel is None or panel.store_days != 224:
        raise ValueError("Для этой версии нужны 224 магазино-дня на ставку")
    ctx = describe(ep, panel)
    ratio = panel.visitors_before / panel.visitors_reference
    if ratio <= 0:
        raise ValueError("Недостаточно посещений")
    traffic = data["traffic"][np.searchsorted(data["thresholds"], ratio)]
    prior = data["priors"][category(ep.supplies[0].lot.category)]
    mu, cov = np.array(prior["mean"]), np.array(prior["cov"])
    total = panel.sales[0].sum()
    # Слабая статистика отдельного товара сильнее стягивается к его категории.
    error = noise(ctx.lifts, total)
    residual = np.linalg.solve(cov + error, ctx.lifts - mu)
    adjusted = mu + cov @ residual
    # Общий знаменатель влияет и на темп без акции, и на обе оценки подъёма.
    correction = np.clip((1 + ctx.lifts) @ residual / total, -0.15, 0.15)
    scale = traffic / ratio * (1 + correction)
    return replace(
        ctx, lifts=adjusted, daily=ctx.daily * scale, volume=ctx.volume * scale
    )


def demand_x(ctx):
    precision = 1 / np.sqrt(max(1, ctx.daily * 224))
    curvature = ctx.lifts[0] - 0.6 * ctx.lifts[1]
    return np.column_stack(
        [
            old.demand_features(ctx, "linear"),
            np.full_like(GRID, precision),
            np.full_like(GRID, curvature**2),
            GRID * precision,
            GRID**2 * precision * curvature,
        ]
    )


def train_demand(folder, data):
    inputs, targets = [], []
    for i in range(SPLITS["demand"][1]):
        ep, panel, s = sample("demand", i)
        ctx = calibrated_context(ep, panel, data)
        inputs.append(demand_x(ctx))
        # Сдвиг к единице позволяет хранить поправку в формате неотрицательного прогноза.
        targets.append(
            1 + s.demand.sum(axis=0).mean(axis=0) / ctx.volume.sum() - curve(ctx)
        )
    x, y = np.vstack(inputs), np.concatenate(targets)
    for key in old.REGRESSORS:
        print(key, len(x), flush=True)
        training.fit(folder, VERSION, FEATURES, key, x, y, regularize=True)


def policy_x(ctx, plans, panel):
    x = old.policy_features(ctx, plans)
    return np.column_stack(
        [
            x,
            np.full(len(x), panel.visitors_before / panel.visitors_reference),
            np.full(len(x), 1 / np.sqrt(panel.sales[0].sum())),
            x[:, 8] * np.sqrt(x[:, 4]),
        ]
    )


def _batch(args):
    bounds, data = args
    inputs, targets = [], []
    for i in range(*bounds):
        ep, panel, s = sample("policy", i)
        ctx = calibrated_context(ep, panel, data)
        plans = optimize(ctx, curve(ctx))
        inputs.append(policy_x(ctx, plans, panel))
        ledger = play(ep, s)
        targets.append((ledger.rates[ledger.best, :, None] == RATE).ravel())
    return np.vstack(inputs), np.concatenate(targets)


def train_policy(folder, data):
    n = SPLITS["policy"][1]
    chunks = [((i, min(i + 250, n)), data) for i in range(0, n, 250)]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as workers:
        batches = list(workers.map(_batch, chunks))
    x = np.vstack([b[0] for b in batches])
    y = np.concatenate([b[1] for b in batches]).astype(int)
    print("Классификатор", len(x), int(y.sum()), flush=True)
    classifier = CatBoostClassifier(
        iterations=200,
        depth=6,
        learning_rate=0.1,
        random_seed=42,
        thread_count=2,
        allow_writing_files=False,
        verbose=False,
    )
    classifier.fit(x, y)
    classifier.save_model(str(folder / "direct.cbm"))
    training.write_json(
        folder / "direct.json",
        {
            "task": VERSION,
            "features": POLICY_FEATURES,
            "rows": len(x),
            "lots": int(y.sum()),
            "sha256": training.digest(folder / "direct.cbm"),
            "guard_bp": old.GUARD_BP,
            "calibration_sha256": training.digest(folder / "calibration.json"),
        },
    )
    restored = load(folder)
    np.testing.assert_allclose(
        classifier.predict_proba(x[:100]), restored.classifier.predict_proba(x[:100])
    )


@dataclass
class Models:
    calibration: dict
    regressors: dict
    classifier: CatBoostClassifier


def load(folder):
    meta = json.loads((folder / "direct.json").read_text())
    data = json.loads((folder / "calibration.json").read_text())
    if (
        meta["task"] != VERSION
        or data["version"] != VERSION
        or tuple(meta["features"]) != POLICY_FEATURES
        or meta["sha256"] != training.digest(folder / "direct.cbm")
        or meta["calibration_sha256"] != training.digest(folder / "calibration.json")
        or meta["guard_bp"] != old.GUARD_BP
    ):
        raise ValueError("Несовместимые веса или калибровка")
    classifier = CatBoostClassifier()
    classifier.load_model(str(folder / "direct.cbm"))
    regressors = {
        k: training.load(folder, k, VERSION, FEATURES) for k in old.REGRESSORS
    }
    return Models(data, regressors, classifier)


def decisions(episode, panel, models):
    ctx = calibrated_context(episode, panel, models.calibration)
    reference = curve(ctx)
    plans = optimize(ctx, reference)
    best = plans.order[0]
    scores = models.classifier.predict_proba(
        policy_x(ctx, plans, panel), thread_count=1
    )[:, 1]
    selected = plans.index(RATE[scores.reshape(-1, len(RATE)).argmax(axis=1)])
    allowed = plans.revenue[selected] * 10000 >= plans.revenue[best] * (
        10000 - old.GUARD_BP
    )
    chosen = {
        "math": (plans, best),
        "direct": (plans, selected),
        "guarded": (plans, selected if allowed else best),
    }
    x = demand_x(ctx)
    for name, model in models.regressors.items():
        factor = reference + old.SMOOTH @ (model.predict(x) - 1)
        plan = optimize(ctx, factor)
        chosen[name] = (plan, plan.order[0])
    return {name: (p.rates_at(i), p.sales[i]) for name, (p, i) in chosen.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = calibrate(args.out)
    print("Трафик", data["traffic"], flush=True)
    train_demand(args.out, data)
    train_policy(args.out, data)
