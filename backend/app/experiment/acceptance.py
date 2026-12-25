"""Итоговая проверка экономики пересчёта по протоколу этапа 6. Печатает JSON."""

import json
from collections import Counter, defaultdict
from decimal import Decimal

import numpy as np

from app.experiment.intraday import replay, scenario
from app.experiment.store_world import play
from app.experiment.world import TRIALS
from app.modules.pricing import live, release

SEED, COUNT, REPEATS = 2606173, 500, 3000


def account(lot, row):
    """Сверка начисленных сумм с независимым балансом количества и денег."""
    supplied = lot.stock * TRIALS
    sold = supplied - row["waste"]
    purchase = int(lot.cost) * supplied
    checkout = sold * int(lot.base) - row["discount"]
    if (
        not 0 <= sold <= supplied
        or not 0 <= row["cashback"] <= checkout
        or checkout - row["cashback"] - purchase != row["profit"]
    ):
        raise ValueError("Нарушен баланс партии")
    return Counter(
        supplied=supplied,
        sold=sold,
        waste=row["waste"],
        purchase=purchase,
        checkout=checkout,
        discount=row["discount"],
        cashback=row["cashback"],
        profit=row["profit"],
    )


def compare_one(model, index, shift):
    episode, signal, events = scenario(index, shift, seed=SEED)
    lot = episode.supplies[0].lot
    ledger = play(episode, events)
    dynamic = replay(episode, signal, events, model, ledger=ledger)
    rows = {
        "morning": dynamic["fixed"],
        "stock": dynamic["stock"],
        "feedback": dynamic["feedback"],
    }
    for key, rate in (("base", 0), ("discount15", 15)):
        i = ledger.index((rate,))
        rows[key] = Counter(
            profit=int(ledger.profit[i]),
            discount=int(ledger.benefit[i, 0]),
            waste=int(ledger.expired[i, 0] + ledger.returned[i, 0]),
        )
    return {k: account(lot, row) for k, row in rows.items()}


def average(value):
    return str(Decimal(int(value)) / TRIALS)


def compare(model, shift):
    totals, gains = defaultdict(Counter), defaultdict(list)
    for i in range(COUNT):
        rows = compare_one(model, i, shift)
        for key, row in rows.items():
            totals[key].update(row)
            if key != "feedback":
                gains[key].append(rows["feedback"]["profit"] - row["profit"])
    sample = np.random.default_rng(SEED + 2000).integers(COUNT, size=(REPEATS, COUNT))
    changes = {}
    for key, diff in gains.items():
        draws = np.sort(np.array(diff, dtype=np.int64)[sample].sum(axis=1))
        changes[key] = {
            "gain_rub": average(sum(diff)),
            "ci95_rub": [average(draws[j]) for j in (75, 2924)],
            "waste_avoided": average(
                totals[key]["waste"] - totals["feedback"]["waste"]
            ),
            "better": sum(v > 0 for v in diff),
            "equal": sum(v == 0 for v in diff),
            "worse": sum(v < 0 for v in diff),
        }
    return {
        "strategies": {
            k: {field: average(v) for field, v in row.items()}
            for k, row in totals.items()
        },
        "feedback_vs": changes,
    }


if __name__ == "__main__":
    model = release.load(release.DEFAULT)
    if (model.version, live.POLICY) != (
        "precision-1/mlp-1.0/623c09c125d9",
        "intraday-1",
    ):
        raise ValueError("Версия не соответствует протоколу этапа 6")
    report = {
        "synthetic": True,
        "version": model.version,
        "policy": live.POLICY,
        "seed": SEED,
        "episodes": COUNT,
        "trials": TRIALS,
        "bootstrap": REPEATS,
        "stable": compare(model, False),
        "shift": compare(model, True),
    }
    print(json.dumps(report, indent=2, allow_nan=False))
