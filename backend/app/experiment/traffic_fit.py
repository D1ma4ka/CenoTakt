"""Калибровка трафика по завершённым дням без кэшбэка, без меток режима."""

import argparse
from pathlib import Path

import numpy as np
from scipy.special import gammaln, logsumexp, pdtrc

from app.experiment.intraday import scenario
from app.experiment.training import write_json
from app.experiment.world import TRIALS
from app.modules.pricing import adaptive, live, release

SEED, COUNT = 7100311, 3000


def likelihood(sold, stock, means):
    # Если товар закончился, известна лишь нижняя граница спроса.
    sold = np.asarray(sold)[:, None]
    log_p = sold * np.log(means) - means - gammaln(sold + 1)
    tail = np.log(np.maximum(pdtrc(stock - 1, means), np.finfo(float).tiny))
    return np.where(sold == stock, tail, log_p)


def fit_mixture(rows):
    if not rows:
        raise ValueError("Нет истории диапазона трафика")
    scores = np.concatenate(rows)
    probs = np.exp(scores - logsumexp(scores, axis=1, keepdims=True))
    weights = np.full(3, 1 / 3)
    # Одна условная партия на уровень не даёт вероятности обнулиться.
    for _ in range(60):
        post = probs * weights
        counts = (post / post.sum(axis=1, keepdims=True)).sum(axis=0)
        weights = (counts + TRIALS) / (len(scores) + 3 * TRIALS)
    return weights.tolist()


def train(model):
    rows = [[], [], []]
    levels = model.context.traffic
    for i in range(COUNT):
        for shift in (False, True):
            ep, signal, events = scenario(i, shift, seed=SEED)
            lot = ep.supplies[0].lot
            estimate = live.prepare(
                [lot], signal, live.Observations(ep.market.history), model, 8
            )
            band = estimate.band
            means = estimate.ctx.volume.sum() * levels / levels[band]
            sold = np.minimum(lot.stock, events.demand[:, :, 0].sum(axis=0))
            rows[band].append(likelihood(sold, lot.stock, means))
    return {
        "synthetic": True,
        "seed": SEED,
        "episodes": COUNT,
        "trials": TRIALS,
        "release": model.version,
        "policy": adaptive.POLICY,
        "examples_by_band": [len(group) for group in rows],
        "prior": [fit_mixture(group) for group in rows],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    target = parser.parse_args().out
    if target.exists():
        parser.error("Нужен новый выходной файл")
    write_json(target, train(release.load(release.DEFAULT)))
