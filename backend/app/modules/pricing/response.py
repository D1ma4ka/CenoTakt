"""Общие признаки и расчёт прогноза при обучении и в приложении."""

from dataclasses import dataclass

import numpy as np

from app.experiment.panel_pricing import GRID, curve

SHRINK = 0.5
BASE_FEATURES = (
    "lift30",
    "lift50",
    "rate",
    "sq",
    "cube",
    "lift30_sq",
    "lift30_cube",
    "lift50_sq",
    "lift50_cube",
)

# Проекция сглаживает скачки между соседними прогнозами без использования
# наблюдений покупок за день решения. Коэффициенты определяются для каждого SKU.
_BASIS = np.column_stack([np.ones_like(GRID), GRID**2, GRID**3])
SMOOTH = _BASIS @ np.linalg.pinv(_BASIS)


def demand_features(ctx, key):
    a, b = ctx.lifts
    ones = np.ones_like(GRID)
    x = np.column_stack(
        [
            a * ones,
            b * ones,
            GRID,
            GRID**2,
            GRID**3,
            a * GRID**2,
            a * GRID**3,
            b * GRID**2,
            b * GRID**3,
        ]
    )
    if key == "catboost":
        return np.column_stack([x, curve(ctx)])
    return x


FEATURES = BASE_FEATURES + (
    "uncertainty",
    "curvature",
    "uncertainty_rate",
    "uncertainty_curve",
)


def demand_x(ctx):
    precision = 1 / np.sqrt(max(1, ctx.daily * 224))
    curvature = ctx.lifts[0] - 0.6 * ctx.lifts[1]
    return np.column_stack(
        [
            demand_features(ctx, "linear"),
            np.full_like(GRID, precision),
            np.full_like(GRID, curvature**2),
            GRID * precision,
            GRID**2 * precision * curvature,
        ]
    )


@dataclass
class Weights:
    model: object
    features: tuple[str, ...]
    meta: dict

    def predict(self, x):
        x = np.asarray(x, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != len(self.features) or not np.isfinite(x).all():
            raise ValueError("Ошибка матрицы признаков")
        if not isinstance(self.model, dict):
            result = self.model.predict(x, thread_count=2)
        else:
            w = self.model
            result = (x - w["mean"]) / w["scale"]
            for i in range(self.meta["layers"]):
                if i:
                    result = np.maximum(result, 0)
                result = result @ w[f"weight{i}"] + w[f"bias{i}"]
            result = result.ravel()
        if result.shape != (len(x),) or not np.isfinite(result).all():
            raise ValueError("Ошибка прогноза")
        return np.maximum(result, 0)


def corrected_curve(reference, prediction):
    diff = SMOOTH @ (prediction - 1)
    return reference + SHRINK * (diff - diff[0])
