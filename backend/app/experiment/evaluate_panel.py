"""Парное сравнение старых и новых стратегий на одних будущих событиях."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from app.experiment import benchmark_ml, cashback, panel_models, store, train_direct
from app.experiment.observed_world import SPLITS, sample
from app.experiment.store_world import play
from app.experiment.training import write_json
from app.experiment.world import TRIALS

PREVIOUS = {k: k if k != "math" else "risk-2.0" for k in panel_models.NAMES}
DRAW_SEED = 92093
REPEATS = 3000


def score(ep, panel, streams, models, previous=None):
    decisions = panel_models.decisions(ep, panel, models)
    offered = {"new_" + k: p[0] for k, p in decisions.items()}
    if previous:
        regressors, classification = previous
        recs, math, plans, _ = benchmark_ml.choose(ep, regressors)
        offered.update({name: plan.rates for name, plan in plans.items()})
        offered.update(train_direct.recommend(ep, *classification, math))
    else:
        recs, math = store.policies(ep)
    ledger = play(ep, streams)
    rows = store.score(ep, ledger, recs, math, plans=offered)
    offered.update(
        {
            k: tuple(store._rate(rec, ep.supplies[0].lot.base) for rec in records)
            for k, records in recs.items()
        }
    )
    n = len(ep.supplies)
    offered.update(
        {
            "base": (0,) * n,
            "fixed": (store.FIXED,) * n,
            "oracle": ledger.rates[ledger.best],
        }
    )
    for key, row in rows.items():
        rates = offered[key]
        row["exact"] = int((ledger.rates[ledger.best] == rates).sum())
        if key.startswith("new_"):
            actual = ledger.gross[ledger.index(rates)] / TRIALS
            error = abs(actual - decisions[key[4:]][1])
            row["unit_error"] = int(np.rint(error * 1e6).sum())
        if (
            row["missing"]
            or row["sold"] + row["waste"] != row["supplied"]
            or row["profit"] != row["checkout"] - row["cashback"] - row["purchase"]
        ):
            raise ValueError("Нарушена полнота или баланс сценария")
    return rows


def intervals(data):
    a = np.asarray(data, dtype=np.int64)
    rng = np.random.default_rng(DRAW_SEED)
    parts = []
    for start in range(0, REPEATS, 100):
        indices = rng.integers(len(a), size=(min(100, REPEATS - start), len(a)))
        parts.append(a[indices].sum(axis=1))
    lots, hits, old = np.vstack(parts).T

    def ci(values):
        return np.quantile(100 * values / lots, [0.025, 0.975]).round(4).tolist()

    return {"hit_ci95_pct": ci(hits), "gain_ci95_pp": ci(hits - old)}


def summarize(row):
    summary = store._report(row)
    summary["exact_hits"] = row["exact"]
    if "unit_error" in row:
        summary["sales_mae_units"] = round(row["unit_error"] / 1e6 / row["lots"], 4)
    return summary


def evaluate(root, split, out):
    models = panel_models.load(root / "observed")
    previous = None
    if split == "test":
        previous = (
            cashback.load_all(root / "v3" / "cashback"),
            train_direct.load(root / "direct"),
        )
    totals = defaultdict(Counter)
    paired = defaultdict(list)
    seed, n = SPLITS[split]
    for i in range(n):
        ep, panel, streams = sample(split, i)
        rows = score(ep, panel, streams, models, previous)
        for group in (
            "all",
            streams.regime,
            "short_history" if len(ep.market.history) < 3 else "history",
            "single" if len(ep.supplies) == 1 else "competing",
        ):
            for name, row in rows.items():
                totals[group, name].update(row)
        if previous:
            for k, old in PREVIOUS.items():
                paired[k].append(
                    [rows[old]["lots"], rows["new_" + k]["hits"], rows[old]["hits"]]
                )
        if split == "stress":
            for case in ("small", "shift"):
                _, changed, _ = sample(split, i, **{case: True})
                alternative = score(ep, changed, streams, models)
                for name, row in alternative.items():
                    totals[case, name].update(row)
    scores = defaultdict(dict)
    for (group, name), row in totals.items():
        scores[group][name] = summarize(row)
    all_scores = scores["all"]
    new = [all_scores["new_" + name] for name in panel_models.NAMES]
    if any(row["lots"] != all_scores["base"]["lots"] for row in new):
        raise ValueError("Разные знаменатели")
    result = {
        "version": panel_models.VERSION,
        "synthetic": True,
        "split": split,
        "seed": seed,
        "episodes": n,
        "trials": TRIALS,
        "all_six_at_least_68": all(100 * r["hits"] >= 68 * r["lots"] for r in new),
        "paired": {k: intervals(data) for k, data in paired.items()},
        "scores": dict(scores),
    }
    write_json(out, result)
    for name, row in all_scores.items():
        print(
            name,
            row["hits"],
            row["hit_percent"],
            row["exact_hits"],
            row["profit"],
            row["cashback"],
            row["waste"],
        )
    print(result["paired"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("split", choices=("dev", "validation", "test", "stress"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    evaluate(args.models, args.split, args.out)
