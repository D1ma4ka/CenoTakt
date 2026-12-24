"""Необученные регрессоры спроса. Импортируются только с группой зависимостей ml."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import numpy as np
from catboost import CatBoostRegressor
from sklearn.exceptions import NotFittedError
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.utils.validation import check_is_fitted

from app.modules.pricing.risk import Evidence, blocked, options


@dataclass(frozen=True)
class DemandForecast:
    price: Decimal  # после кэшбэка
    saving: Decimal
    demand: float  # шт. за горизонт прогноза
    sales: float  # шт. с учётом доступного остатка


def candidates(
    lot: Evidence, features: Sequence[float]
) -> tuple[list[Decimal], np.ndarray]:
    """Общие признаки партии и последним столбцом доля кэшбэка для каждого варианта."""
    reason = blocked(lot)
    if reason:
        raise ValueError(reason)
    context = np.asarray(features, dtype=np.float64)
    if context.ndim != 1 or not np.isfinite(context).all():
        raise ValueError("Нужен одномерный вектор конечных числовых признаков")
    prices = options(lot)
    matrix = np.empty((len(prices), context.size + 1), dtype=np.float64)
    matrix[:, :-1] = context
    matrix[:, -1] = [(lot.base - price) / lot.base for price in prices]
    return prices, matrix


def _forecasts(
    lot: Evidence, prices: list[Decimal], values: np.ndarray
) -> list[DemandForecast]:
    if values.shape != (len(prices),) or not np.isfinite(values).all():
        raise ValueError("Ожидался один конечный прогноз спроса на каждую ставку")
    result = []
    for price, value in zip(prices, values, strict=True):
        demand = max(0.0, float(value))
        result.append(
            DemandForecast(price, lot.base - price, demand, min(demand, lot.stock))
        )
    return result


@dataclass(frozen=True)
class DemandModel:
    version: str
    estimator: LinearRegression | CatBoostRegressor | MLPRegressor

    def predict(self, lot: Evidence, features: Sequence[float]) -> list[DemandForecast]:
        """Оценить допустимые варианты по порядку, без выбора ставки и изменения цен."""
        if isinstance(self.estimator, CatBoostRegressor):
            if not self.estimator.is_fitted():
                raise NotFittedError(f"Модель {self.version} ещё не обучена")
        else:
            check_is_fitted(self.estimator, msg=f"Модель {self.version} ещё не обучена")
        prices, matrix = candidates(lot, features)
        values = np.asarray(self.estimator.predict(matrix), dtype=np.float64)
        return _forecasts(lot, prices, values)


def linear_regression() -> DemandModel:
    return DemandModel("linear-regression-1.0", LinearRegression())


def catboost_regression() -> DemandModel:
    return DemandModel(
        "catboost-1.0",
        CatBoostRegressor(
            loss_function="RMSE",
            task_type="CPU",
            allow_writing_files=False,
            verbose=False,
            random_seed=42,
        ),
    )


def neural_network() -> DemandModel:
    return DemandModel(
        "mlp-1.0",
        MLPRegressor(hidden_layer_sizes=(64, 32), activation="relu", random_state=42),
    )
