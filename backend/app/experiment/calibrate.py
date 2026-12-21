"""Эмпирическая кривая по партиям с запасом на выборке разработки."""

from statistics import mean

from app.experiment.world import CATEGORIES, TRIALS, scenarios


def sample():
    for lot, sales in scenarios("dev"):
        if sales[0] and sales[-1] < lot.stock * TRIALS * 0.75:
            weight = [1.1, 0.95, 1.2, 1.05][CATEGORIES.index(lot.category)]
            age = 2 - lot.days / lot.life
            yield [(x / sales[0] - 1) / (weight * age) for x in sales]


if __name__ == "__main__":
    print([round(mean(z) * 1000) for z in zip(*sample(), strict=True)])
