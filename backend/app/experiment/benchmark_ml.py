"""Парное сравнение кэшбэка на независимых траекториях store-1."""

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path

import numpy as np

from app.experiment import cashback, store
from app.experiment.store_world import VERSION, draw, play
from app.experiment.training import FACTORIES, write_json
from app.experiment.world import TRIALS
from app.modules.pricing import risk, risk_v2


def choose(episode, models):
    recs, decisions = store.policies(episode)
    segments = cashback.windows(episode)
    if not segments:
        base = episode.supplies[0].lot.base
        fallback = cashback.Plan(
            tuple(store._rate(d.recommendation, base) for d in decisions),
            np.array([float(d.forecast.sales) for d in decisions]),
            np.array([float(d.forecast.expiry_probability) for d in decisions]),
        )
        return recs, decisions, dict.fromkeys(models, fallback), True
    plans = {
        name: cashback.optimize(episode, segments, cashback.forecast(segments, *model))
        for name, model in models.items()
    }
    return recs, decisions, plans, False


def assess(episode, streams, models):
    recs, decisions, plans, fallback = choose(episode, models)
    ledger = play(episode, streams)
    rows = store.score(
        episode, ledger, recs, decisions, plans={k: p.rates for k, p in plans.items()}
    )
    for key, plan in plans.items():
        idx = ledger.index(plan.rates)
        errors = abs(ledger.gross[idx] / TRIALS - plan.sales)
        freq = ledger.expiry_events[idx] / TRIALS
        brier = freq * (1 - plan.expiry) ** 2 + (1 - freq) * plan.expiry**2
        rows[key].update(
            forecasts=len(errors),
            sales_error=int(np.rint(errors * 1e6).sum()),
            brier=int(np.rint(brier * 1e6).sum()),
            fallback=int(fallback),
        )
    return rows


def ranking(row):
    return (D(row["profit"]), -D(row["waste"]), -D(row["cashback"]))


def evaluate(folder, split):
    if split not in ("validation", "test"):
        raise ValueError("Нужны validation или test")
    selected = None
    if split == "test":
        selected = json.loads((folder / "validation.json").read_text())["selected"]
    models = cashback.load_all(folder)
    seed, count = cashback.SAMPLES[split]
    totals = defaultdict(Counter)
    for i in range(count):
        episode, streams = draw(seed, i)
        rows = assess(episode, streams, models)
        for group in (
            "all",
            streams.regime,
            "short_history" if len(episode.market.history) < 3 else "history",
            "single" if len(episode.supplies) == 1 else "competing",
        ):
            for name, row in rows.items():
                totals[group, name].update(row)
    scores = defaultdict(dict)
    for (group, name), row in totals.items():
        scores[group][name] = store._report(row)
        if name in models:
            scores[group][name]["fallback_episodes"] = row["fallback"]
    if split == "validation":
        selected = max(
            [risk.VERSION, risk_v2.VERSION, *FACTORIES],
            key=lambda key: ranking(scores["all"][key]),
        )
    result = {
        "task": cashback.TASK,
        "generator": VERSION,
        "synthetic": True,
        "split": split,
        "seed": seed,
        "episodes": count,
        "trials": TRIALS,
        "selected": selected,
        "scores": dict(scores),
    }
    write_json(folder / (split + ".json"), result)
    print("По валидации выбран", selected)
    print(json.dumps(scores["all"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["train", "validation", "test"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.mode == "train":
        cashback.train(args.folder)
    else:
        evaluate(args.folder, args.mode)
