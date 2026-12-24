"""Дополнительная оценка требуемого объёма наблюдений без переобучения."""

import argparse
from dataclasses import replace
from pathlib import Path

import numpy as np

from app.experiment.observed_world import SPLITS, sample
from app.experiment.panel_models import NAMES, decisions, load
from app.experiment.store_world import play
from app.experiment.training import write_json

SIZES = {"stress": (5, 10, 20), "pilot_size": (5, 10), "pilot_24": (8,)}
SEEDS = {"stress": 92061, "pilot_size": 92077, "pilot_24": 92113}


def subset(full, index, shops, *, seed=SEEDS["stress"]):
    """Пуассоновское прореживание. Каждый счётчик сокращается независимо."""
    if shops not in (5, 8, 10, 20) or full.store_days != 50 * 28:
        raise ValueError("Неподдерживаемый размер группы")
    rng = np.random.default_rng([seed, index, shops])
    probability = shops / 50
    return replace(
        full,
        sales=rng.binomial(full.sales, probability),
        store_days=shops * 28,
        visitors_before=int(rng.binomial(full.visitors_before, probability)),
        visitors_reference=int(rng.binomial(full.visitors_reference, probability)),
    )


def evaluate(root, out, split="stress"):
    if split not in SIZES:
        raise ValueError("Разбиение не предназначено для оценки объёма")
    sizes = SIZES[split]
    thinning_seed = SEEDS[split]
    models = load(root)
    hits = {size: dict.fromkeys(NAMES, 0) for size in sizes}
    seed, count = SPLITS[split]
    lots = 0
    for i in range(count):
        ep, panel, streams = sample(split, i)
        proposals = {
            size: decisions(ep, subset(panel, i, size, seed=thinning_seed), models)
            for size in sizes
        }
        ledger = play(ep, streams)
        optimal = ledger.rates[ledger.best]
        lots += len(optimal)
        for size, plans in proposals.items():
            for k, (rates, _) in plans.items():
                hits[size][k] += int((20 * abs(optimal - rates) <= 100 - optimal).sum())
    scores = {
        size: {k: round(100 * v / lots, 3) for k, v in row.items()}
        for size, row in hits.items()
    }
    write_json(
        out,
        {
            "synthetic": True,
            "split": split,
            "seed": seed,
            "thinning_seed": thinning_seed,
            "episodes": count,
            "lots": lots,
            "hits": hits,
            "hit_percent": scores,
        },
    )
    print(scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--split", choices=tuple(SIZES), default="stress")
    args = parser.parse_args()
    evaluate(args.models, args.out, args.split)
