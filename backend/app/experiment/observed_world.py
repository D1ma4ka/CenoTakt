"""Эксперимент с дополнительными прошлыми наблюдениями к исходным эпизодам store-1."""

from dataclasses import dataclass

import numpy as np

from app.experiment.store_world import _context, _events
from app.experiment.world import RATES

SPLITS = {
    "demand": (92003, 10000),
    "policy": (92009, 12000),
    "dev": (92011, 600),
    "validation": (92033, 1200),
    "test": (92041, 2400),
    "stress": (92051, 600),
    "pilot_size": (92073, 2400),
    "pilot_24": (92107, 4800),
}
ARMS = (0, 30, 50)


@dataclass(frozen=True)
class Panel:
    # Только наблюдения. Строки — акции, столбцы — периоды 08–13, 13–17, 17–22.
    sales: np.ndarray
    store_days: int
    visitors_before: int
    visitors_reference: int


def _observe(state, rng, small=False, shift=False):
    # Ранее завершённые акции прошли при обычной активности. Число
    # магазино-дней приводится к единичной календарной экспозиции.
    exposure = 28 * (2 if small else 50)
    response = state.response[[RATES.index(r) for r in ARMS]]
    means = exposure * state.pace * (1 + response[:, None]) * state.slot_share
    sales = rng.poisson(means)
    previous_shock = 1 if shift else state.shock
    traffic = 100 if small else 2500
    before = int(rng.poisson(traffic * previous_shock))
    reference = int(rng.poisson(traffic))
    return Panel(sales, exposure, before, reference)


def sample(split, index, *, small=False, shift=False, new_events=None):
    seed, count = SPLITS[split]
    if not 0 <= index < count:
        raise ValueError("Номер за пределами разбиения")
    ep, state, future = _context(seed, index)
    panel = _observe(state, np.random.default_rng([seed, index, 50001]), small, shift)
    if new_events is not None:
        future = np.random.default_rng([seed, index, 50002, new_events])
    return ep, panel, _events(ep, state, future)
