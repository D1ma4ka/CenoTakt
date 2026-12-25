"""Как меняется эталон остатка дня при одной и той же истории продаж."""

import argparse
from collections import Counter
from math import log, sqrt
from pathlib import Path

import numpy as np

from app.experiment.adaptive_eval import METERS, reference
from app.experiment.ambiguity import hindsight_hits
from app.experiment.intraday import scenario
from app.experiment.store_world import HOURS, _context, _events
from app.experiment.training import write_json
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import live, release

SEED, COUNT, REPEATS = 7400311, 500, 16


def audit_one(model, index):
    # Обеим версиям счётчика соответствует одно скрытое состояние и один день.
    ep, _, events = scenario(index, False, seed=SEED)
    _, state, _ = _context(SEED, index)
    lot = ep.supplies[0].lot
    prefixes = {}
    for meter, shift in METERS.items():
        _, signal, _ = scenario(index, shift, seed=SEED)
        item = live.recommend(
            [lot], signal, live.Observations(ep.market.history), model, 8
        )[0]
        morning = int(item.recommendation.saving * 100 / lot.base)
        prefixes[meter] = events.demand[:, :, RATES.index(morning)].cumsum(axis=0)
    futures = [
        _events(ep, state, np.random.default_rng([SEED, index, 50003, j]))
        for j in range(REPEATS)
    ]
    rows = {k: {} for k in METERS}
    for slot, hour in enumerate(HOURS[1:], 1):
        frequencies = {
            k: Counter(int(stock) for stock in lot.stock - q[slot - 1] if stock > 0)
            for k, q in prefixes.items()
        }
        stocks = sorted(set().union(*frequencies.values()))
        best = {}
        if stocks:
            optima = [
                [reference(f, slot, stock, int(lot.base))[0] for stock in stocks]
                for f in futures
            ]
            best = dict(zip(stocks, hindsight_hits(optima).tolist(), strict=True))
        for k, counts in frequencies.items():
            rows[k][str(hour)] = Counter(
                decisions=sum(counts.values()),
                hits=sum(n * best[q] for q, n in counts.items()),
                perfect=sum(n for q, n in counts.items() if best[q] == REPEATS),
            )
    return rows


def bound(totals, n):
    # Для любой стратегии с ожидаемой долей попаданий r разность
    # (лучшие попадания / REPEATS − r × решения) / TRIALS лежит в [-r,1-r].
    # Её ожидание неотрицательно, применяем неравенство Хёффдинга по партиям.
    decisions = totals["decisions"]
    rate = totals["hits"] / (decisions * REPEATS)
    margin = TRIALS * sqrt(n * log(20) / 2) / decisions
    return {
        "decisions": decisions,
        "perfect": totals["perfect"],
        "best_hits": totals["hits"],
        "optimistic_pct": round(100 * rate, 5),
        "upper_95_pct": round(100 * min(1.0, rate + margin), 5),
    }


def diagnose():
    model = release.load(release.DEFAULT)
    totals = {k: {str(h): Counter() for h in HOURS[1:]} for k in METERS}
    for i in range(COUNT):
        rows = audit_one(model, i)
        for k, checks in rows.items():
            for hour, record in checks.items():
                totals[k][hour].update(record)
    return {
        "synthetic": True,
        "seed": SEED,
        "episodes": COUNT,
        "trials": TRIALS,
        "repeats": REPEATS,
        "release": model.version,
        "results": {
            k: {h: bound(row, COUNT) for h, row in checks.items()}
            for k, checks in totals.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    target = parser.parse_args().out
    if target.exists():
        parser.error("Нужен новый выходной файл")
    write_json(target, diagnose())
