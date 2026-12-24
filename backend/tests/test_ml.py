"""Проверки конструкций и границ прогноза. Обучение не запускается."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import numpy as np
import pytest

from app.modules.pricing.risk import Evidence

pytest.importorskip(
    "catboost", reason="Установите группу ml", exc_type=ModuleNotFoundError
)
pytest.importorskip(
    "sklearn", reason="Установите группу ml", exc_type=ModuleNotFoundError
)

from catboost import CatBoostRegressor
from sklearn.exceptions import NotFittedError
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor

from app.modules.pricing import ml

TODAY = date(2026, 12, 24)
LOT = Evidence(D("100.01"), D(60), TODAY, TODAY, TODAY, "Хлеб", 5, None, 0)


@pytest.mark.parametrize(
    "factory,estimator",
    [
        (ml.linear_regression, LinearRegression),
        (ml.catboost_regression, CatBoostRegressor),
        (ml.neural_network, MLPRegressor),
    ],
)
def test_models_start_untrained_and_independent(factory, estimator):
    model = factory()
    assert isinstance(model.estimator, estimator)
    assert model.estimator is not factory().estimator
    with pytest.raises(NotFittedError, match=model.version):
        model.predict(LOT, [1, 2])


def test_candidate_matrix_respects_price_limits_and_rounding():
    prices, matrix = ml.candidates(replace(LOT, cap=D(7)), [2, 4])
    assert prices == [D("100.01"), D("95.01"), D("93.01")]
    np.testing.assert_array_equal(matrix[:, :-1], [[2, 4]] * 3)
    np.testing.assert_allclose(matrix[:, -1], [0, 500 / 10001, 700 / 10001])
    assert ml.candidates(replace(LOT, cap=D(0)), [0])[0] == [LOT.base]


def test_invalid_inputs():
    with pytest.raises(ValueError, match="Нет в наличии"):
        ml.candidates(replace(LOT, stock=0), [1])
    with pytest.raises(ValueError, match="признаков"):
        ml.candidates(LOT, [np.nan])


def test_forecast_contract_without_weights():
    prices = [D("100.01"), D("95.01"), D("90.01")]
    forecasts = ml._forecasts(LOT, prices, np.array([-1, 2.5, 7]))
    assert [f.demand for f in forecasts] == [0, 2.5, 7]
    assert [f.sales for f in forecasts] == [0, 2.5, 5]
    assert all(f.price + f.saving == LOT.base for f in forecasts)
    for invalid in [np.zeros((3, 1)), np.zeros(2), np.array([0, np.inf, 3])]:
        with pytest.raises(ValueError, match="прогноз"):
            ml._forecasts(LOT, prices, invalid)
