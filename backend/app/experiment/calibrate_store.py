"""Табличная калибровка только по законченным эпизодам разработки store-1."""

from collections import defaultdict
from decimal import Decimal as D
from itertools import pairwise

from app.experiment.store_world import generate
from app.experiment.world import RATES, TRIALS
from app.modules.pricing.demand import calendar, estimate, remaining

# Границы семи групп относительной ошибки базового темпа в перцентилях.
BOUNDS = (0, 5, 15, 35, 65, 85, 95, 100)


def calibrate():
    extra = [D(0)] * len(RATES)
    ordinary = 0
    ratios = defaultdict(list)
    for i in range(10_000, 11_000):
        episode, flows = generate("dev", i)
        lots = [s.lot for s in episode.supplies]
        prior = estimate(lots, episode.market)
        # В синтетике наблюдаем весь поток заявок даже при нехватке товара.
        counts = flows.demand.sum(axis=(0, 1)).tolist()
        ordinary += counts[0]
        for j, count in enumerate(counts):
            extra[j] += (count - counts[0]) / prior.elasticity
        exposure = sum(
            calendar(day, prior.summer)
            * (remaining(episode.market.hour) if day == lots[0].today else 1)
            for day in sorted(set(flows.days))
        )
        ratios[prior.days < 3].append(D(counts[0]) / TRIALS / exposure / prior.daily)
    yield "response", tuple(round(n * 1000 / ordinary) for n in extra)
    for short, values in sorted(ratios.items()):
        values.sort()
        edges = [round(len(values) * p / 100) for p in BOUNDS]
        yield (
            "short" if short else "history",
            tuple(
                round(sum(values[left:right]) * 1000 / (right - left))
                for left, right in pairwise(edges)
            ),
        )


if __name__ == "__main__":
    for key, curve in calibrate():
        print(key, curve)
