"""Сравнение замороженных моделей на новых независимых траекториях store-1."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path

import numpy as np

from app.experiment import benchmark_ml, cashback, store, train_direct
from app.experiment.direct import SPLITS, TASK
from app.experiment.store_world import VERSION, draw, play
from app.experiment.training import write_json
from app.experiment.world import TRIALS

BOOTSTRAP = 5000
BOOT_SEED = 81071


def assess(ep, streams, previous, models, limit):
    # Передаём исполнителям только информацию на момент решения.
    recs, decisions, plans, _ = benchmark_ml.choose(ep, previous)
    proposals = train_direct.recommend(ep, models, limit, decisions)
    offered = {name: plan.rates for name, plan in plans.items()} | proposals
    ledger = play(ep, streams)
    result = store.score(ep, ledger, recs, decisions, plans=offered)
    n = len(ep.supplies)
    chosen = {
        "base": (0,) * n,
        "fixed": (store.FIXED,) * n,
        "oracle": ledger.rates[ledger.best],
    }
    chosen.update(offered)
    for name, records in recs.items():
        chosen[name] = tuple(
            store._rate(rec, ep.supplies[0].lot.base) for rec in records
        )
    for k, row in result.items():
        if row["missing"]:
            raise ValueError("store-1 ожидает все ставки, пропуск требует проверки")
        row["exact"] = int((ledger.rates[ledger.best] == chosen[k]).sum())
        if (
            row["sold"] + row["waste"] != row["supplied"]
            or row["profit"] != row["checkout"] - row["cashback"] - row["purchase"]
        ):
            raise ValueError("Нарушен баланс сценария")
    return result


def compare(rows, key):
    return [
        rows[key]["lots"],
        rows[key]["hits"] - rows["linear"]["hits"],
        rows[key]["profit"] - rows["risk-2.0"]["profit"],
    ]


def paired_interval(data):
    """Перевыборка целых эпизодов с обеими партиями, одинаковая для всех моделей."""
    a = np.asarray(data, dtype=np.int64)
    rng = np.random.default_rng(BOOT_SEED)
    parts = []
    for start in range(0, BOOTSTRAP, 100):
        indices = rng.integers(len(a), size=(min(100, BOOTSTRAP - start), len(a)))
        parts.append(a[indices].sum(axis=1))
    lots, hits, profit = np.vstack(parts).T
    q = [0.025, 0.975]
    price_ci = np.quantile(100 * hits / lots, q, method="nearest")
    profit_ci = np.quantile(profit, q, method="nearest")
    return {
        "hits_vs_linear_pp": round(100 * int(a[:, 1].sum()) / int(a[:, 0].sum()), 4),
        "hits_ci95_pp": price_ci.round(4).tolist(),
        "profit_vs_risk2_rub": str(D(int(a[:, 2].sum())) / TRIALS),
        "profit_ci95_rub": [str(D(int(v)) / TRIALS) for v in profit_ci],
    }


def evaluate(folder, baselines, out):
    previous = cashback.load_all(baselines)
    models, limit = train_direct.load(folder)
    seed, n = SPLITS["test"]
    totals = defaultdict(Counter)
    paired = defaultdict(list)
    for i in range(n):
        ep, streams = draw(seed, i)
        rows = assess(ep, streams, previous, models, limit)
        for group in (
            "all",
            streams.regime,
            "short_history" if len(ep.market.history) < 3 else "history",
            "single" if len(ep.supplies) == 1 else "competing",
        ):
            for name, row in rows.items():
                totals[group, name].update(row)
        for name in models:
            paired[name].append(compare(rows, name))
    scores = defaultdict(dict)
    for (group, name), row in totals.items():
        scores[group][name] = store._report(row) | {
            "exact_hits": row["exact"],
            "exact_pct": round(100 * row["exact"] / row["lots"], 4),
        }
    result = {
        "task": TASK,
        "synthetic": True,
        "generator": VERSION,
        "seed": seed,
        "episodes": n,
        "trials": TRIALS,
        "bootstrap_draws": BOOTSTRAP,
        "bootstrap_seed": BOOT_SEED,
        "paired": {k: paired_interval(v) for k, v in paired.items()},
        "scores": dict(scores),
    }
    write_json(out, result)
    for k, r in scores["all"].items():
        print(k, r["hits"], r["hit_percent"], r["profit"], r["waste"], r["cashback"])
    print(result["paired"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("baselines", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    evaluate(args.models, args.baselines, args.out)
