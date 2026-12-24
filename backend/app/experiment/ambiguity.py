"""Оптимистическая граница точности одной ставки при одинаковой истории."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from math import log, sqrt
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from app.experiment.store_world import draw, play
from app.experiment.training import write_json
from app.experiment.world import RATES

SEED, COUNT, REPEATS = 81047, 800, 20


def hindsight_hits(optima):
    # Продолжение × партия × кандидат. Цена пропорциональна 100 минус ставка.
    reference = np.asarray(optima)[:, :, None]
    matches = 20 * abs(reference - np.array(RATES)) <= 100 - reference
    return matches.sum(axis=0).max(axis=1)


def replicate(index):
    rates = []
    for j in range(REPEATS):
        ep, streams = draw(SEED, index, continuation=j)
        ledger = play(ep, streams)
        rates.append(ledger.rates[ledger.best])
    return hindsight_hits(rates).tolist()


def summarize(samples):
    counts = np.array([v for row in samples for v in row])
    # Для истинной доли r случайная величина hits / REPEATS - r * lots
    # на одном эпизоде имеет размах не более двух. Эпизоды независимы.
    upper = (counts.sum() / REPEATS + sqrt(2 * len(samples) * log(20))) / len(counts)
    return {
        "seed": SEED,
        "episodes": len(samples),
        "continuations": REPEATS,
        "lots": len(counts),
        "perfect_lots": int(np.sum(counts == REPEATS)),
        "optimistic_hit_pct": round(100 * float(counts.mean()) / REPEATS, 4),
        "hoeffding_upper_95_pct": round(100 * min(1.0, float(upper)), 4),
        "histogram_best_hits": np.bincount(counts, minlength=REPEATS + 1).tolist(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        result = summarize(list(pool.map(replicate, range(COUNT), chunksize=4)))
    write_json(args.out, result)
    print(result)
