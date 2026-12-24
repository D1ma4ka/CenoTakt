"""Прямое обучение ставкам совместного эталона store-1. Только автономный опыт."""

from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context

import numpy as np

from app.experiment.store_world import Episode, draw, play
from app.experiment.world import RATES
from app.modules.pricing.demand import PROFILES, calendar, category, estimate, remaining
from app.modules.pricing.risk import blocked, options

SPLITS = {"train": (81017, 32000), "validation": (81023, 2000), "test": (81031, 2400)}
TASK = "direct-store1-v1"
DAY = timedelta(days=1)
FEATURES = (
    "position",
    "lot_count",
    "stock",
    "other_stock",
    "history_days",
    "daily",
    "sensitivity",
    "hour",
    "days_available",
    "days_until_arrival",
    "exposure",
    "volume",
    "stock_per_buyer",
    "other_stock_per_buyer",
    "total_stock_per_buyer",
    "first_stock_per_buyer",
    "last_stock_per_buyer",
    "share_of_stock",
    "before_overlap",
    "overlap",
    "after_overlap",
    "first_surplus",
    "last_surplus",
    "remaining_per_buyer",
    "relative_pace",
)


def features(episode: Episode):
    """По строке на партию. Спрос в окне вычислен только из доступной истории."""
    supplies = episode.supplies
    lots = [s.lot for s in supplies]
    if not 1 <= len(lots) <= 2 or len({lot.base for lot in lots}) != 1:
        raise ValueError("Ожидаются одна или две партии одного SKU")
    today = lots[0].today
    starts = [s.arrival or today for s in supplies]
    for lot, start in zip(lots, starts, strict=True):
        if (
            blocked(lot)
            or lot.today != today
            or lot.category != lots[0].category
            or not today <= start <= lot.expires
            or lot.base % 20
            or options(lot) != [lot.base * (100 - r) / 100 for r in RATES]
        ):
            raise ValueError("Партия вне условий store-1")
    if starts[0] != today or (
        len(lots) == 2 and not (starts[1] <= lots[0].expires < lots[1].expires)
    ):
        raise ValueError("Ожидается последовательность партий store-1")
    demand = estimate(lots, episode.market)
    daily = float(demand.daily)
    hour = episode.market.hour
    if not demand.known_category or daily <= 0 or not 8 <= hour < 22:
        raise ValueError("Нет ожидаемого потока")

    def exposure(a, b):
        return float(
            sum(
                calendar(a + i * DAY, demand.summer)
                * (remaining(hour) if a + i * DAY == today else 1)
                for i in range((b - a).days)
            )
        )

    end = lots[0].expires + DAY
    first = lots[0].stock
    last = lots[-1].stock if len(lots) == 2 else 0
    early = exposure(today, starts[-1]) if last else exposure(today, end)
    shared = exposure(starts[-1], end) if last else 0
    late = exposure(end, lots[-1].expires + DAY)
    first_ratio = first / ((early + shared) * daily)
    last_ratio = last / ((shared + late) * daily) if last else 0
    total = (first + last) / ((early + shared + late) * daily)
    prior = PROFILES[category(lots[0].category)][0]
    rows = []
    for j, lot in enumerate(lots):
        days = (lot.expires - starts[j]).days + 1
        length = shared + (late if j else early)
        independent = late if j else early
        surplus = max(0, lot.stock - independent * daily)
        rows.append(
            [
                j,
                len(lots),
                lot.stock,
                first + last - lot.stock,
                demand.days,
                daily,
                float(demand.elasticity),
                hour,
                days,
                (starts[j] - today).days,
                length,
                length * daily,
                last_ratio if j else first_ratio,
                first_ratio if j else last_ratio,
                total,
                first_ratio,
                last_ratio,
                lot.stock / (first + last),
                early,
                shared,
                late,
                first - early * daily,
                last - late * daily,
                surplus / (shared * daily) if last else 0,
                daily / prior,
            ]
        )
    return np.array(rows, dtype=np.float64)


def _batch(bounds):
    seed = SPLITS["train"][0]
    x, y = [], []
    for i in range(*bounds):
        ep, streams = draw(seed, i)
        ledger = play(ep, streams)
        x.append(features(ep))
        y.append(ledger.rates[ledger.best])
    return np.vstack(x), np.concatenate(y)


def training_data(workers=2):
    stop = SPLITS["train"][1]
    chunks = [(i, min(stop, i + 500)) for i in range(0, stop, 500)]
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as pool:
        x, y = zip(*pool.map(_batch, chunks), strict=True)
    return np.vstack(x), np.concatenate(y)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out")
    args = parser.parse_args()
    x, y = training_data()
    np.savez_compressed(
        args.out, x=x, y=y, features=FEATURES, task=TASK, split=SPLITS["train"]
    )
    print(len(x), np.unique(y, return_counts=True))
