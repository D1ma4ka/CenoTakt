"""Поправка к приросту спроса и выбор ставки с учётом соседних планов."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from catboost import CatBoostClassifier

from app.experiment import calibrated, panel_models, precision_context, training
from app.experiment.panel_pricing import RATE, curve, optimize
from app.experiment.precision_context import VERSION, context
from app.experiment.precision_world import SPLITS, sample
from app.experiment.store_world import play
from app.experiment.world import TRIALS

POLICY_FEATURES = calibrated.POLICY_FEATURES + (
    "left_margin",
    "right_margin",
    "gap_per_buyer",
    "gap_per_sqrt_buyer",
    "sales_fraction",
    "extra_buyers",
    "relative_stock",
    "volume_outside_overlap",
)
SHRINK = 0.5


def policy_x(ctx, plans, panel):
    x = calibrated.policy_x(ctx, plans, panel)
    parts = []
    for j, stock in enumerate(ctx.stocks):
        # Лучший совместный план при каждом возможном значении ставки j.
        rows = np.arange(len(plans.rates)).reshape(len(RATE), -1)
        if j:
            rows = rows.T
        best = rows[np.arange(len(RATE)), plans.revenue[rows].argmax(axis=1)]
        revenue = plans.revenue[best]
        sales = plans.sales[best, j]
        volume = ctx.volume[1] + ctx.volume[2 * j]
        # Относительное отставание от максимума и от соседних ставок.
        scale = max(int(revenue.max()), 1)
        gap = (revenue.max() - revenue) / scale
        step = np.diff(revenue) / scale
        parts.append(
            np.column_stack(
                [
                    np.r_[0, step],
                    np.r_[-step, 0],
                    gap * ctx.volume.sum() / max(volume, 1),
                    gap * ctx.volume.sum() / np.sqrt(max(volume, 1)),
                    sales / stock,
                    sales - sales[0],
                    np.full(len(RATE), stock / max(volume, 1)),
                    np.full(len(RATE), ctx.volume[2 * j]),
                ]
            )
        )
    return np.column_stack([x, np.vstack(parts)])


def train_demand(folder, data):
    features, targets = [], []
    for i in range(SPLITS["demand"][1]):
        ep, panel, streams = sample("demand", i)
        ctx = context(ep, panel, data)
        features.append(calibrated.demand_x(ctx))
        # Общие покупатели отменяются в разности. Отдельно учим только отклик.
        buyers = streams.demand.sum(axis=(0, 1))
        lift = (buyers - buyers[0]) / (TRIALS * ctx.volume.sum())
        targets.append(1 + lift - (curve(ctx) - 1))
    x, y = np.vstack(features), np.concatenate(targets)
    for name in panel_models.REGRESSORS:
        print(name, len(x), flush=True)
        training.fit(folder, VERSION, calibrated.FEATURES, name, x, y, regularize=True)


def batch(args):
    bounds, params = args
    inputs, targets = [], []
    for i in range(*bounds):
        ep, panel, streams = sample("policy", i)
        ctx = context(ep, panel, params)
        plans = optimize(ctx, curve(ctx))
        inputs.append(policy_x(ctx, plans, panel))
        ledger = play(ep, streams)
        targets.append((ledger.rates[ledger.best, :, None] == RATE).ravel())
    return np.vstack(inputs), np.concatenate(targets)


def train_policy(folder, data):
    n = SPLITS["policy"][1]
    chunks = [((i, min(i + 1000, n)), data) for i in range(0, n, 1000)]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as workers:
        batches = list(workers.map(batch, chunks))
    x = np.vstack([b[0] for b in batches])
    y = np.concatenate([b[1] for b in batches]).astype(int)
    print("Классификатор", len(x), int(y.sum()), flush=True)
    classifier = CatBoostClassifier(
        iterations=240,
        depth=6,
        learning_rate=0.08,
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
            "guard_bp": panel_models.GUARD_BP,
            "shrink": SHRINK,
            "context_sha256": training.digest(folder / "context.json"),
        },
    )
    restored = load(folder)
    np.testing.assert_allclose(
        classifier.predict_proba(x[:100]), restored.classifier.predict_proba(x[:100])
    )


@dataclass(frozen=True)
class Models:
    calibration: precision_context.Parameters
    regressors: dict[str, training.Weights]
    classifier: CatBoostClassifier


def load(folder):
    meta = json.loads((folder / "direct.json").read_text())
    if (
        meta["task"] != VERSION
        or tuple(meta["features"]) != POLICY_FEATURES
        or meta["sha256"] != training.digest(folder / "direct.cbm")
        or meta["context_sha256"] != training.digest(folder / "context.json")
        or meta["guard_bp"] != panel_models.GUARD_BP
        or meta["shrink"] != SHRINK
    ):
        raise ValueError("Несовместимые веса или контекст")
    classifier = CatBoostClassifier()
    classifier.load_model(str(folder / "direct.cbm"))
    regressors = {
        k: training.load(folder, k, VERSION, calibrated.FEATURES)
        for k in panel_models.REGRESSORS
    }
    return Models(
        precision_context.load(folder / "context.json"), regressors, classifier
    )


def decisions(episode, panel, models):
    ctx = context(episode, panel, models.calibration)
    reference = curve(ctx)
    plans = optimize(ctx, reference)
    best = plans.order[0]
    scores = models.classifier.predict_proba(
        policy_x(ctx, plans, panel), thread_count=1
    )[:, 1]
    selected = plans.index(RATE[scores.reshape(-1, len(RATE)).argmax(axis=1)])
    allowed = plans.revenue[selected] * 10000 >= plans.revenue[best] * (
        10000 - panel_models.GUARD_BP
    )
    chosen = {
        "math": (plans, best),
        "direct": (plans, selected),
        "guarded": (plans, selected if allowed else best),
    }
    x = calibrated.demand_x(ctx)
    for name, model in models.regressors.items():
        diff = panel_models.SMOOTH @ (model.predict(x) - 1)
        factor = reference + SHRINK * (diff - diff[0])
        plan = optimize(ctx, factor)
        chosen[name] = (plan, plan.order[0])
    return {name: (p.rates_at(i), p.sales[i]) for name, (p, i) in chosen.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    params = precision_context.load(args.out / "context.json")
    train_demand(args.out, params)
    train_policy(args.out, params)
