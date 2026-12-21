"""Независимый синтетический эксперимент. Деньги в целых рублях."""

from dataclasses import dataclass
from random import Random

SPLITS = {"dev": (137, 2400), "validation": (271, 600), "test": (593, 1200)}
RATES = tuple(range(0, 51, 5))
CATEGORIES = ("Молочные", "Хлеб", "Мясо", "Овощи")
TRIALS = 40


@dataclass(frozen=True)
class Lot:
    key: str
    category: str
    base: int
    cost: int
    stock: int
    days: int
    life: int
    sold: int | None


def scenarios(split):
    seed, n = SPLITS[split]
    for i in range(n):
        rng = Random(seed * 100000 + i)
        cat = rng.randrange(4)
        base = 20 * rng.randint(3, 18)
        cost = base * rng.randint(45, 85) // 100
        life = rng.randint(7, 28)
        days = rng.randint(0, min(life - 3, 12))
        stock = rng.randint(6, 80)
        pace = rng.uniform(1, 12)
        sold = None if rng.random() < 0.15 else max(0, round(rng.gauss(3 * pace, 1.3)))
        lot = Lot(f"{split}-{i}", CATEGORIES[cat], base, cost, stock, days, life, sold)
        # Скрытые параметры и будущие события доступны только симулятору.
        sensitivity = rng.uniform(0.85, 1.15) * [1.1, 0.95, 1.2, 1.05][cat]
        urgency = (life - days) / life
        market = pace * (days + 1)
        units = [0] * len(RATES)
        for _ in range(TRIALS):
            traffic = max(0, rng.gauss(market, market * 0.15))
            regular = round(traffic)
            seekers = round(traffic * sensitivity * (1 + urgency))
            # Покупатели с индивидуальным порогом выгоды, включая не откликнувшихся.
            bins = [0] * 12
            for _ in range(seekers):
                threshold = rng.betavariate(1.6, 2.4) * 0.68
                bins[min(11, 1 + int(threshold * 20))] += 1
            for j in range(len(RATES)):
                regular += bins[j]
                units[j] += min(stock, regular)
        yield lot, units


def optimum(lot, units):
    return max(
        range(len(RATES)),
        key=lambda j: (
            units[j] * (lot.base * (100 - RATES[j]) // 100)
            - TRIALS * lot.stock * lot.cost
        ),
    )
