"""Два сравнения на общих потоках. Срезы для точности и целый день для денег."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction
from functools import cache, partial
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from app.experiment import intraday
from app.experiment.acceptance import account, average
from app.experiment.store_world import HOURS
from app.experiment.training import digest, write_json
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import adaptive, live, release

SPLITS = {"validation": (7200311, 300), "test": (7300311, 1000)}
METERS = {"stable": False, "shift": True}
REPEATS = 3000
VERSION = "precision-1/mlp-1.0/623c09c125d9"


def reference(future, slot, stock, base):
    """Перебор оставшегося дня. Новая выборка возвратов с первой будущей покупки."""
    demand = future.demand[slot:].sum(axis=0)
    gross = np.minimum(stock, demand)
    returns = future.refunds[0][np.arange(TRIALS)[:, None], gross]
    net = (gross - returns).sum(axis=0)
    payouts = net * (base * np.asarray(RATES) // 100)
    revenue = net * base - payouts
    best = int(np.lexsort((RATES, payouts, -net, -revenue))[0])
    return RATES[best], revenue


def score(rate, optimum, revenue, base):
    error = abs(rate - optimum) * base // 100
    return Counter(
        decisions=1,
        hits=int(20 * error <= base * (100 - optimum) // 100),
        error=error,
        loss=int(revenue[RATES.index(optimum)] - revenue[RATES.index(rate)]),
    )


def policies_for(ep, signal, model, candidates):
    """Расчёт на полной сетке для одной партии с ценой, кратной 20 рублям."""
    lot = ep.supplies[0].lot
    if len(ep.supplies) != 1 or lot.base % 20 or lot.expires != lot.today:
        raise ValueError("Нужна одна партия последнего дня с ценой, кратной 20")
    history = live.Observations(ep.market.history)
    initial = live.recommend([lot], signal, history, model, 8)[0].recommendation
    morning = int(initial.saving * 100 / lot.base)
    # При неизменных признаках SKU текущий запас влияет только на ограничение
    # продаж. Для каждой точки пересчёта заранее строим кривую спроса.
    estimates = {h: live.prepare([lot], signal, history, model, h) for h in HOURS[1:]}

    @cache
    def decide(name, hour, stock, sales):
        estimate = estimates[hour]
        ctx = replace(estimate.ctx, stocks=(stock,))
        plans, _ = live.reprice(
            replace(estimate, ctx=ctx), sales, traffic=candidates.get(name)
        )
        # При полной сетке и цене, кратной 20, порядок планов на базе 100
        # совпадает с live.best_plan для фактической цены.
        return plans.rates_at(plans.order[0])[0]

    methods = {
        name: partial(decide, name) for name in ("stock", "feedback", *candidates)
    }
    return morning, methods


def checkpoints(ep, events, future, morning, methods):
    lot = ep.supplies[0].lot
    base = int(lot.base)
    result = {}
    for slot, hour in enumerate(HOURS[1:], 1):
        # До среза у всех одна ставка. Будущее не участвует в получении решений.
        purchases = events.demand[:slot, :, RATES.index(morning)].sum(axis=0)
        counts = Counter(map(int, purchases))
        rows = {k: Counter() for k in ("fixed", *methods)}
        for sold, n in counts.items():
            stock = lot.stock - sold
            if stock <= 0:
                continue
            sales = ((D(morning) / 100, sold),) if sold else ()
            rates = {"fixed": morning}
            for name, decide in methods.items():
                rates[name] = decide(hour, stock, None if name == "stock" else sales)
            best, revenue = reference(future, slot, stock, base)
            for name, rate in rates.items():
                row = score(rate, best, revenue, base)
                rows[name].update({k: n * v for k, v in row.items()})
        result[str(hour)] = rows
    return result


def episode(model, candidates, seed, i, shift):
    ep, signal, events, future = intraday.scenario(
        i, shift, seed=seed, with_reference=True
    )
    morning, methods = policies_for(ep, signal, model, candidates)
    scores = checkpoints(ep, events, future, morning, methods)
    outcomes = intraday.simulate(ep, events, morning, methods)
    lot = ep.supplies[0].lot
    return scores, {k: account(lot, v) for k, v in outcomes.items()}


def batch(i, *, seed, candidates):
    model = release.current()
    if model is None or model.version != VERSION:
        raise ValueError("Для опыта нужен исходный выпуск MLP")
    return {
        label: episode(model, candidates, seed, i, shift)
        for label, shift in METERS.items()
    }


def interval(draws):
    values = np.sort(draws)
    return [round(float(values[i]), 5) for i in (75, 2924)]


def summarize(rows, candidates, seed):
    n = len(rows)
    draws = np.random.default_rng(seed + 2000).integers(n, size=(REPEATS, n))
    names = ("fixed", "stock", "feedback", *candidates)
    scores = {}
    for hour in ("13", "17"):
        counts = np.asarray([p[hour]["feedback"]["decisions"] for p, _ in rows])
        total = int(counts.sum())
        sample_n = counts[draws].sum(axis=1)
        if not total or (sample_n == 0).any():
            raise ValueError("Нет открытых решений в выборке")
        old = np.asarray([p[hour]["feedback"]["hits"] for p, _ in rows])
        group = {}
        for name in names:
            items = [p[hour][name] for p, _ in rows]
            hits = np.asarray([r["hits"] for r in items])
            if not np.array_equal(counts, [r["decisions"] for r in items]):
                raise ValueError("Разные знаменатели методов")
            diff = (hits - old)[draws].sum(axis=1)
            group[name] = {
                "hits": int(hits.sum()),
                "hit_pct": round(100 * int(hits.sum()) / total, 5),
                "gain_pp": round(100 * int((hits - old).sum()) / total, 5),
                "gain_ci95_pp": interval(100 * diff / sample_n),
                "price_mae_rub": str(
                    round(D(sum(r["error"] for r in items)) / total, 5)
                ),
                "mean_regret_rub": str(
                    round(D(sum(r["loss"] for r in items)) / (total * TRIALS), 5)
                ),
            }
        scores[hour] = {
            "decisions": total,
            "sold_out": n * TRIALS - total,
            "methods": group,
        }
    economic = {}
    for name in names:
        totals = Counter()
        changes = []
        for _, money in rows:
            totals.update(money[name])
            changes.append(money[name]["profit"] - money["feedback"]["profit"])
        gains = np.asarray(changes)[draws].sum(axis=1)
        economic[name] = {
            **{k: average(v) for k, v in totals.items()},
            "gain_rub": average(sum(changes)),
            "gain_ci95_rub": [average(v) for v in np.sort(gains)[[75, 2924]]],
        }
    return {"checkpoints": scores, "day": economic}


def select(reports, candidates):
    def key(name):
        accuracy = sum(
            Fraction(group["methods"][name]["hits"], group["decisions"])
            for report in reports.values()
            for group in report["checkpoints"].values()
        )
        profit = sum(D(report["day"][name]["profit"]) for report in reports.values())
        return (accuracy, profit, -candidates[name].weight)

    return max(candidates, key=key)


def eligible_for_default(reports, chosen):
    return all(
        D(report["day"][chosen]["gain_ci95_rub"][0]) > 0
        and all(
            group["methods"][chosen]["hits"] >= group["methods"]["feedback"]["hits"]
            for group in report["checkpoints"].values()
        )
        for report in reports.values()
    )


def evaluate(folder, split, workers):
    seed, n = SPLITS[split]
    model = release.load(release.DEFAULT)
    calibration = digest(folder / "calibration.json")
    weights = (1, 2)
    if split == "test":
        validation = json.loads(
            (folder / "validation.json").read_text(encoding="utf-8")
        )
        if (
            validation["split"] != "validation"
            or validation["seed"] != SPLITS["validation"][0]
            or validation["calibration_sha256"] != calibration
            or validation["release"] != model.version
        ):
            raise ValueError("Валидация не соответствует калибровке")
        previous = {f"adaptive_{w}": adaptive.read(folder, model, w) for w in weights}
        selected = select(validation["results"], previous)
        if (
            previous[selected].weight != validation["selected_weight"]
            or validation["baseline"] != live.POLICY
            or validation["policy"] != adaptive.POLICY
            or validation["episodes"] != SPLITS["validation"][1]
        ):
            raise ValueError("После валидации изменился выбор модели")
        weights = (validation["selected_weight"],)
    candidates = {f"adaptive_{w}": adaptive.read(folder, model, w) for w in weights}
    work = partial(batch, seed=seed, candidates=candidates)
    if workers == 1:
        results = list(map(work, range(n)))
    else:
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("spawn")
        ) as pool:
            results = list(pool.map(work, range(n), chunksize=8))
    reports = {
        name: summarize([r[name] for r in results], candidates, seed) for name in METERS
    }
    chosen = select(reports, candidates)
    output = {
        "synthetic": True,
        "split": split,
        "seed": seed,
        "episodes": n,
        "trials": TRIALS,
        "release": model.version,
        "baseline": live.POLICY,
        "policy": adaptive.POLICY,
        "bootstrap": REPEATS,
        "calibration_sha256": calibration,
        "selected_weight": candidates[chosen].weight,
        "results": reports,
    }
    if split == "test":
        output["validation_sha256"] = digest(folder / "validation.json")
        output["eligible_for_default"] = eligible_for_default(reports, chosen)
        output["target_reached"] = all(
            10 * g["methods"][chosen]["hits"] >= 9 * g["decisions"]
            for report in reports.values()
            for g in report["checkpoints"].values()
        )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("out", type=Path)
    parser.add_argument("--models", type=Path, default=adaptive.DEFAULT)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Нужен новый выходной файл")
    write_json(args.out, evaluate(args.models, args.split, args.workers))
