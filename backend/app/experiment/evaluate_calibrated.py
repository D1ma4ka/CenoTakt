"""Парное сравнение с observed-1 при одинаковых данных о трафике и акциях."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from app.experiment import calibrated, evaluate_panel, panel_models, store, training
from app.experiment.store_world import play
from app.experiment.world import TRIALS

SPLITS = ("validation", "stress", "test")


def score(ep, panel, streams, previous, current):
    plans = {}
    for prefix, module, models in (
        ("old_", panel_models, previous),
        ("new_", calibrated, current),
    ):
        for name, result in module.decisions(ep, panel, models).items():
            plans[prefix + name] = result
    recs, math = store.policies(ep)
    ledger = play(ep, streams)
    rows = store.score(
        ep, ledger, recs, math, plans={k: v[0] for k, v in plans.items()}
    )
    for key, (rates, forecast) in plans.items():
        row = rows[key]
        row["exact"] = int((ledger.rates[ledger.best] == rates).sum())
        actual = ledger.gross[ledger.index(rates)] / TRIALS
        row["unit_error"] = int(np.rint(abs(forecast - actual) * 1e6).sum())
        if (
            row["missing"]
            or row["sold"] + row["waste"] != row["supplied"]
            or row["profit"] != row["checkout"] - row["cashback"] - row["purchase"]
            or row["loss"] < 0
            or row["lots"] != len(ep.supplies)
        ):
            raise ValueError("Нарушена полнота или баланс сценария")
    return rows


def block(args):
    root, split, start, end = args
    previous = panel_models.load(root / "observed")
    current = calibrated.load(root / "calibrated")
    totals = defaultdict(Counter)
    paired = defaultdict(list)
    for i in range(start, end):
        ep, panel, streams = calibrated.sample(split, i)
        rows = score(ep, panel, streams, previous, current)
        n = len(ep.supplies)
        for group in ("all", streams.regime, "single" if n == 1 else "competing"):
            for name, row in rows.items():
                totals[group, name].update(row)
        for name in panel_models.NAMES:
            paired[name].append(
                [n, rows["new_" + name]["hits"], rows["old_" + name]["hits"]]
            )
    return totals, paired


def choose(totals):
    # При равенстве попаданий предпочтительнее меньший убыток и меньшая выплата.
    def key(name):
        row = totals["all", "new_" + name]
        return row["hits"], row["profit"], -row["cashback"]

    return {
        "accuracy": max(panel_models.NAMES, key=key),
        "profit": max(panel_models.NAMES, key=lambda k: key(k)[1:]),
    }


def evaluate(root, split, out):
    if split not in SPLITS:
        raise ValueError("Для сравнения нужна отложенная выборка")
    seed, count = calibrated.SPLITS[split]
    if split != "validation":
        validation = json.loads((root / "calibrated" / "validation.json").read_text())
        if (
            validation["version"] != calibrated.VERSION
            or validation["split"] != "validation"
        ):
            raise ValueError("Нужен выбор моделей на валидации")
        selection = validation["selection"]
    totals = defaultdict(Counter)
    paired = defaultdict(list)
    tasks = [(root, split, 0, count // 2), (root, split, count // 2, count)]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as workers:
        for partial, pairs in workers.map(block, tasks):
            for key, row in partial.items():
                totals[key].update(row)
            for name, values in pairs.items():
                paired[name].extend(values)
    if split == "validation":
        selection = choose(totals)
    scores = defaultdict(dict)
    for (group, name), row in totals.items():
        scores[group][name] = (
            evaluate_panel.summarize(row) if "exact" in row else store._report(row)
        )
    all_rows = scores["all"]
    if any(
        row["lots"] != all_rows["oracle"]["lots"] or row["episodes"] != count
        for row in all_rows.values()
    ):
        raise ValueError("Разные знаменатели")
    result = {
        "version": calibrated.VERSION,
        "baseline": panel_models.VERSION,
        "synthetic": True,
        "split": split,
        "seed": seed,
        "thinning_seed": seed + 1000,
        "episodes": count,
        "trials": TRIALS,
        "selection": selection,
        "bootstrap_repeats": evaluate_panel.REPEATS,
        "bootstrap_seed": evaluate_panel.DRAW_SEED,
        "paired": {k: evaluate_panel.intervals(values) for k, values in paired.items()},
        "scores": dict(scores),
    }
    training.write_json(out, result)
    print(split, selection, all_rows["oracle"]["lots"])
    for name in panel_models.NAMES:
        a, b = all_rows["old_" + name], all_rows["new_" + name]
        print(
            name,
            a["hit_percent"],
            b["hit_percent"],
            result["paired"][name]["gain_ci95_pp"],
            a["profit"],
            b["profit"],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    evaluate(args.models, args.split, args.out)
