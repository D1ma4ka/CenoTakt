"""Подбор классификатора по закрытой от обучения валидации store-1."""

import argparse
import json
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

import numpy as np
from catboost import CatBoostClassifier

from app.experiment.direct import FEATURES, SPLITS, TASK, features
from app.experiment.store import _rate
from app.experiment.store_world import draw, play
from app.experiment.training import digest, write_json
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import risk_v2
from app.modules.pricing.demand import estimate

STEPS = (60, 120, 200)
DEPTHS = (4, 6)
LIMITS = (10, 25, 50, 100, 200, 500)


def fit(x, y):
    for depth in DEPTHS:
        model = CatBoostClassifier(
            iterations=max(STEPS),
            depth=depth,
            learning_rate=0.1,
            loss_function="MultiClass",
            random_seed=42,
            thread_count=2,
            verbose=False,
            allow_writing_files=False,
        )
        model.fit(x, y)
        for trees in STEPS:
            variant = model.copy()
            variant.shrink(trees)
            yield (depth, trees), variant


def predict(model, x):
    if x.ndim != 2 or x.shape[1] != len(FEATURES) or not np.isfinite(x).all():
        raise ValueError("Ошибка признаков")
    return model.predict(x, thread_count=2).ravel().astype(int)


def reference(episode, decisions):
    return tuple(
        _rate(d.recommendation, s.lot.base)
        for s, d in zip(episode.supplies, decisions, strict=True)
    )


def cost_of_change(episode, decisions, rates):
    """Потеря ожидаемой выручки по risk-2.0 в базисных пунктах. Будущий поток неизвестен."""
    lots = [s.lot for s in episode.supplies]
    market = episode.market
    demand = estimate(lots, market)
    starts = [s.arrival or s.lot.today for s in episode.supplies]
    offers = [
        risk_v2._offers(lot, demand, market)[RATES.index(rate)]
        for lot, rate in zip(lots, rates, strict=True)
    ]
    flows = risk_v2._windows(lots, starts, demand, market.hour)
    counts = risk_v2._sales(lots, flows, offers)
    expected = [
        risk_v2._forecast(lot, offer, sales, market)
        for lot, offer, sales in zip(lots, offers, counts, strict=True)
    ]
    baseline = sum(d.forecast.profit for d in decisions)
    revenue = baseline + sum(lot.cost * lot.stock for lot in lots)
    if revenue <= 0:
        return D("Infinity")
    return (baseline - sum(f.profit for f in expected)) * 10000 / revenue


def constrained(episode, decisions, rates, limit):
    fallback = reference(episode, decisions)
    if rates == fallback or cost_of_change(episode, decisions, rates) > limit:
        return fallback
    return rates


def _metrics(ledger, rates):
    idx = ledger.index(rates)
    optimum = ledger.rates[ledger.best]
    hits = 20 * abs(ledger.rates[idx] - optimum) <= 100 - optimum
    return {
        "hits": int(hits.sum()),
        "lots": len(rates),
        "profit": int(ledger.profit[idx]),
        "cashback": int(ledger.benefit[idx].sum()),
    }


def _report(c):
    return {
        "hits": c["hits"],
        "lots": c["lots"],
        "hit_pct": round(100 * c["hits"] / c["lots"], 4),
        "profit": str(D(c["profit"]) / TRIALS),
        "cashback": str(D(c["cashback"]) / TRIALS),
    }


def _rank(c):
    return (c["hits"], c["profit"], -c["cashback"])


def validate(models):
    seed, n = SPLITS["validation"]
    episodes = []
    x = []
    for i in range(n):
        episode, streams = draw(seed, i)
        x.append(features(episode))
        episodes.append((episode, play(episode, streams)))
    x = np.vstack(x)
    predictions = {hp: predict(model, x) for hp, model in models.items()}
    direct = {hp: Counter() for hp in models}
    guarded = {(hp, k): Counter() for hp in models for k in LIMITS}
    base = Counter()
    offset = 0
    for ep, ledger in episodes:
        decisions = risk_v2.optimize(ep.supplies, ep.market)
        fallback = reference(ep, decisions)
        original = _metrics(ledger, fallback)
        base.update(original)
        changes = {fallback: (D(0), original)}
        for hp, rates in predictions.items():
            proposal = tuple(rates[offset : offset + len(fallback)].tolist())
            if proposal not in changes:
                changes[proposal] = (
                    cost_of_change(ep, decisions, proposal),
                    _metrics(ledger, proposal),
                )
            loss, metrics = changes[proposal]
            direct[hp].update(metrics)
            for k in LIMITS:
                guarded[hp, k].update(metrics if loss <= k else original)
        offset += len(fallback)
    winner = max(direct, key=lambda key: _rank(direct[key]))
    safe = [key for key, v in guarded.items() if v["profit"] >= base["profit"]]
    selected = (
        max(safe, key=lambda key: _rank(guarded[key]))
        if safe
        else max(guarded, key=lambda key: (guarded[key]["profit"], _rank(guarded[key])))
    )
    return (
        winner,
        selected,
        {
            "validation": SPLITS["validation"],
            "risk-2.0": _report(base),
            "direct": [
                {"depth": d, "trees": t, **_report(v)} for (d, t), v in direct.items()
            ],
            "guarded": [
                {"depth": d, "trees": t, "basis_points": k, **_report(v)}
                for ((d, t), k), v in guarded.items()
            ],
            "matched_profit": bool(safe),
        },
    )


def train(source, folder):
    with np.load(source, allow_pickle=False) as data:
        if (
            tuple(data["features"]) != FEATURES
            or tuple(data["split"]) != SPLITS["train"]
            or data["task"].item() != TASK
        ):
            raise ValueError("Данные вне протокола")
        x, y = data["x"], data["y"]
    if (
        len(x) != len(y)
        or not SPLITS["train"][1] <= len(x) <= 2 * SPLITS["train"][1]
        or not np.isin(y, RATES).all()
        or len(np.unique(y)) < 2
    ):
        raise ValueError("Неполная разметка")
    print("Обучение", len(x), flush=True)
    models = dict(fit(x, y))
    print("Валидация", flush=True)
    winner, (guarded, limit), scores = validate(models)
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "validation.json", scores)
    selected = {"direct": winner, "guarded": guarded}
    weights = {}
    for depth, trees in set(selected.values()):
        model = models[depth, trees]
        name = f"d{depth}-t{trees}.cbm"
        model.save_model(str(folder / name))
        weights[name] = digest(folder / name)
    write_json(
        folder / "selection.json",
        {
            "task": TASK,
            "features": FEATURES,
            "rate_grid": RATES,
            "train": SPLITS["train"],
            "train_lots": len(y),
            "rate_counts": [int((y == r).sum()) for r in RATES],
            "models": {key: f"d{d}-t{t}.cbm" for key, (d, t) in selected.items()},
            "sha256": weights,
            "basis_points": limit,
        },
    )
    restored, _ = load(folder)
    for name, hp in selected.items():
        np.testing.assert_array_equal(
            predict(restored[name], x[:100]), predict(models[hp], x[:100])
        )
    print(selected, limit, scores["matched_profit"])


def load(folder):
    meta = json.loads((folder / "selection.json").read_text())
    if (
        meta["task"] != TASK
        or tuple(meta["features"]) != FEATURES
        or tuple(meta["rate_grid"]) != RATES
        or set(meta["models"]) != {"direct", "guarded"}
        or meta["basis_points"] not in LIMITS
    ):
        raise ValueError("Несовместимая версия")
    models = {}
    loaded = {}
    for key, name in meta["models"].items():
        if name in loaded:
            models[key] = loaded[name]
            continue
        if digest(folder / name) != meta["sha256"][name]:
            raise ValueError("Ошибка контрольной суммы")
        model = CatBoostClassifier()
        model.load_model(str(folder / name))
        classes = [r for r, n in zip(RATES, meta["rate_counts"], strict=True) if n]
        if list(model.classes_) != classes:
            raise ValueError("Набор классов не соответствует разметке")
        models[key] = loaded[name] = model
    return models, meta["basis_points"]


def recommend(episode, models, limit, decisions=None):
    x = features(episode)
    if decisions is None:
        decisions = risk_v2.optimize(episode.supplies, episode.market)
    direct = tuple(predict(models["direct"], x).tolist())
    proposal = (
        direct
        if models["direct"] is models["guarded"]
        else tuple(predict(models["guarded"], x).tolist())
    )
    return {
        "direct": direct,
        "guarded": constrained(episode, decisions, proposal, limit),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    train(args.data, args.out)
