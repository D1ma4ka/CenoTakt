"""Новые разбиения store-1 и диагностика случайности после принятия решения."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from math import log, sqrt
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from app.experiment.ambiguity import hindsight_hits
from app.experiment.observed_world import _observe
from app.experiment.panel_size import subset
from app.experiment.store_world import _context, _events, play
from app.experiment.training import write_json
from app.experiment.world import TRIALS

SPLITS = {
    "calendar": (113101, 12000),
    "demand": (113107, 16000),
    "policy": (113119, 20000),
    "dev": (113131, 1200),
    "validation": (113137, 2400),
    "test": (113149, 12000),
    "stress": (113161, 1200),
    "diagnostic": (113177, 1800),
}
REPEATS = 16


def sample(split, index, *, new_events=None):
    seed, count = SPLITS[split]
    if not 0 <= index < count:
        raise ValueError("Номер за пределами разбиения")
    ep, state, future = _context(seed, index)
    full = _observe(
        state, np.random.default_rng([seed, index, 50001]), shift=split == "stress"
    )
    panel = subset(full, index, 8, seed=seed + 1000)
    if new_events is not None:
        future = np.random.default_rng([seed, index, 50002, new_events])
    return ep, panel, _events(ep, state, future)


def replicate(index):
    # Скрытые параметры и наблюдения фиксированы. Меняются только покупки и возвраты.
    seed, _ = SPLITS["diagnostic"]
    ep, state, _ = _context(seed, index)
    rates = []
    for j in range(REPEATS):
        future = np.random.default_rng([seed, index, 50002, j])
        ledger = play(ep, _events(ep, state, future))
        rates.append(ledger.rates[ledger.best])
    return state.regime, hindsight_hits(rates).tolist()


def summarize(samples):
    counts = np.asarray([v for row in samples for v in row])
    # Для доли r размах «средние попадания − r × партии» не превышает двух.
    upper = (counts.sum() / REPEATS + sqrt(2 * len(samples) * log(20))) / len(counts)
    return {
        "episodes": len(samples),
        "lots": len(counts),
        "perfect_lots": int(np.sum(counts == REPEATS)),
        "optimistic_hit_pct": round(100 * float(counts.mean()) / REPEATS, 4),
        "hoeffding_upper_95_pct": round(100 * min(1.0, float(upper)), 4),
        "histogram_best_hits": np.bincount(counts, minlength=REPEATS + 1).tolist(),
    }


def diagnose(path):
    seed, n = SPLITS["diagnostic"]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as workers:
        data = list(workers.map(replicate, range(n), chunksize=4))
    result = {
        "synthetic": True,
        "seed": seed,
        "continuations": REPEATS,
        "trials": TRIALS,
        "all": summarize([row for _, row in data]),
        "regimes": {
            k: summarize([row for mode, row in data if mode == k])
            for k in ("low", "normal", "high")
        },
    }
    write_json(path, result)
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    diagnose(parser.parse_args().out)
