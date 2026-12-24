"""Обучение прогноза спроса и выбора ставки с наблюдениями до решения."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from catboost import CatBoostClassifier

from app.experiment import training
from app.experiment.observed_world import SPLITS, sample
from app.experiment.panel_pricing import GRID, RATE, curve, describe, optimize
from app.experiment.store_world import play

VERSION = "observed-1"
REGRESSORS = tuple(training.FACTORIES)
NAMES = (*REGRESSORS, "math", "direct", "guarded")
FEATURES = (
    "lift30",
    "lift50",
    "rate",
    "sq",
    "cube",
    "lift30_sq",
    "lift30_cube",
    "lift50_sq",
    "lift50_cube",
)
POLICY_FEATURES = (
    "rate",
    "position",
    "lots",
    "supply",
    "volume",
    "overlap",
    "lift30",
    "lift50",
    "gap",
    "rank",
    "gap_zero",
    "neighbors",
    "other_rate",
    "share",
)
GUARD_BP = 50
# Проекция сглаживает скачки между соседними прогнозами без использования
# наблюдений покупок за день решения. Коэффициенты определяются для каждого SKU.
_BASIS = np.column_stack([np.ones_like(GRID), GRID**2, GRID**3])
SMOOTH = _BASIS @ np.linalg.pinv(_BASIS)


def demand_features(ctx, key):
    a, b = ctx.lifts
    ones = np.ones_like(GRID)
    x = np.column_stack(
        [
            a * ones,
            b * ones,
            GRID,
            GRID**2,
            GRID**3,
            a * GRID**2,
            a * GRID**3,
            b * GRID**2,
            b * GRID**3,
        ]
    )
    if key == "catboost":
        return np.column_stack([x, curve(ctx)])
    return x


def schema(key):
    return FEATURES + ("smooth_lift",) if key == "catboost" else FEATURES


def policy_features(ctx, plans):
    # Прогнозные разрывы дохода. Никаких фактических продаж в признаках.
    rows = []
    for j, stock in enumerate(ctx.stocks):
        if len(ctx.stocks) == 1:
            conditional = plans.revenue
            other = np.zeros_like(RATE)
        else:
            matrix = plans.revenue.reshape(len(RATE), len(RATE))
            if j:
                matrix = matrix.T
            conditional = matrix.max(axis=1)
            other = RATE[matrix.argmax(axis=1)]
        gap = (conditional.max() - conditional) / max(int(conditional.max()), 1)
        rank = np.argsort(np.argsort(gap, kind="stable"), kind="stable")
        neighbors = np.minimum(np.r_[1, gap[:-1]], np.r_[gap[1:], 1]) - gap
        volume = ctx.volume[1] + ctx.volume[j * 2]
        context = [j, len(ctx.stocks), stock, volume, ctx.volume[1], *ctx.lifts]
        rows.append(
            np.column_stack(
                [
                    RATE,
                    np.tile(context, (len(RATE), 1)),
                    gap,
                    rank,
                    np.full_like(gap, gap[0]),
                    neighbors,
                    other,
                    np.full_like(gap, stock / sum(ctx.stocks)),
                ]
            )
        )
    return np.vstack(rows)


def _batch(bounds):
    x, y = [], []
    for i in range(*bounds):
        ep, panel, streams = sample("policy", i)
        ctx = describe(ep, panel)
        plans = optimize(ctx, curve(ctx))
        x.append(policy_features(ctx, plans))
        ledger = play(ep, streams)
        optimal = ledger.rates[ledger.best]
        y.extend((optimal[:, None] == RATE).ravel())
    return np.vstack(x), np.array(y, dtype=int)


def _demand(folder):
    contexts, labels = [], []
    for i in range(SPLITS["demand"][1]):
        ep, panel, streams = sample("demand", i)
        ctx = describe(ep, panel)
        contexts.append(ctx)
        labels.append(streams.demand.sum(axis=0).mean(axis=0) / ctx.volume.sum())
    y = np.concatenate(labels)
    for key in REGRESSORS:
        x = np.vstack([demand_features(ctx, key) for ctx in contexts])
        print(key, len(x), flush=True)
        training.fit(folder, VERSION, schema(key), key, x, y)


def _policy(folder):
    stop = SPLITS["policy"][1]
    chunks = [(i, min(stop, i + 250)) for i in range(0, stop, 250)]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as workers:
        samples = list(workers.map(_batch, chunks))
    x = np.vstack([a for a, _ in samples])
    y = np.concatenate([b for _, b in samples])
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
            "guard_bp": GUARD_BP,
        },
    )
    reloaded = load_policy(folder)
    np.testing.assert_allclose(
        classifier.predict_proba(x[:100]), reloaded.predict_proba(x[:100])
    )


def load_policy(folder):
    meta = json.loads((folder / "direct.json").read_text())
    path = folder / "direct.cbm"
    if (
        meta["task"] != VERSION
        or tuple(meta["features"]) != POLICY_FEATURES
        or meta["guard_bp"] != GUARD_BP
        or training.digest(path) != meta["sha256"]
    ):
        raise ValueError("Несовместимый классификатор")
    model = CatBoostClassifier()
    model.load_model(str(path))
    return model


def load(folder):
    return {
        key: training.load(folder, key, VERSION, schema(key)) for key in REGRESSORS
    }, load_policy(folder)


def decisions(episode, panel, models):
    regressors, classifier = models
    ctx = describe(episode, panel)
    plans = optimize(ctx, curve(ctx))
    best = plans.order[0]
    scores = classifier.predict_proba(policy_features(ctx, plans), thread_count=1)[:, 1]
    proposed = plans.index(RATE[scores.reshape(-1, len(RATE)).argmax(axis=1)])
    allowed = plans.revenue[proposed] * 10000 >= plans.revenue[best] * (
        10000 - GUARD_BP
    )
    chosen = {
        "math": (plans, best),
        "direct": (plans, proposed),
        "guarded": (plans, proposed if allowed else best),
    }
    for key, weights in regressors.items():
        factor = weights.predict(demand_features(ctx, key))
        if key in ("catboost", "mlp"):
            factor = SMOOTH @ factor
        candidate = optimize(ctx, factor)
        chosen[key] = (candidate, candidate.order[0])
    return {name: (p.rates_at(i), p.sales[i]) for name, (p, i) in chosen.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--part", choices=("policy", "demand", "all"), default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.part in ("demand", "all"):
        _demand(args.out)
    if args.part in ("policy", "all"):
        _policy(args.out)
