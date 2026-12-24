"""Общие регрессоры для двух автономных опытов. Загрузка без pickle."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from catboost import CatBoostRegressor
from sklearn.preprocessing import StandardScaler

from app.modules.pricing.ml import (
    catboost_regression,
    linear_regression,
    neural_network,
)
from app.modules.pricing.response import Weights

FACTORIES = {
    "linear": linear_regression,
    "catboost": catboost_regression,
    "mlp": neural_network,
}


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(folder: Path, key: str, task: str, features: tuple[str, ...]) -> Weights:
    if key not in FACTORIES:
        raise ValueError("Неизвестная модель")
    meta = json.loads((folder / f"{key}.json").read_text())
    path = folder / (key + (".cbm" if key == "catboost" else ".npz"))
    if (
        meta["task"] != task
        or meta["model"] != FACTORIES[key]().version
        or tuple(meta["features"]) != features
        or digest(path) != meta["sha256"]
    ):
        raise ValueError("Несовместимые веса или схема")
    if key == "catboost":
        model = CatBoostRegressor()
        model.load_model(str(path))
    else:
        with np.load(path, allow_pickle=False) as arrays:
            model = dict(arrays)
    return Weights(model, features, meta)


def fit(folder, task, features, key, x, y, *, regularize=False):
    """Фиксированные настройки. Сразу проверить переносимость сохранённых весов."""
    spec = FACTORIES[key]()
    estimator = spec.estimator
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (key + (".cbm" if key == "catboost" else ".npz"))
    sample = x[:128]
    meta = {"task": task, "model": spec.version, "features": features, "rows": len(x)}
    if key == "catboost":
        estimator.set_params(
            iterations=100 if regularize else 300,
            depth=5 if regularize else 7,
            learning_rate=0.08,
            thread_count=2,
        )
        estimator.fit(x, y)
        estimator.save_model(str(path))
    else:
        scaler = StandardScaler()
        normalized = scaler.fit_transform(x)
        if key == "mlp":
            estimator.set_params(
                batch_size=min(1024, len(x)),
                learning_rate_init=0.002,
                n_iter_no_change=5,
                tol=0.0005 if regularize else 0.00015,
                alpha=1.0 if regularize else 0.0001,
                max_iter=100 if regularize else 60,
            )
        estimator.fit(normalized, y)
        sample = normalized[:128]
        if key == "linear":
            layers = [(estimator.coef_[:, None], np.atleast_1d(estimator.intercept_))]
        else:
            layers = list(zip(estimator.coefs_, estimator.intercepts_, strict=True))
            meta["epochs"] = int(estimator.n_iter_)
        meta["layers"] = len(layers)
        arrays = {"mean": scaler.mean_, "scale": scaler.scale_}
        for i, (w, b) in enumerate(layers):
            arrays[f"weight{i}"], arrays[f"bias{i}"] = w, b
        np.savez_compressed(path, **arrays)
    meta["sha256"] = digest(path)
    write_json(folder / f"{key}.json", meta)
    weights = load(folder, key, task, features)
    np.testing.assert_allclose(
        weights.predict(x[:128]), np.maximum(estimator.predict(sample), 0), atol=1e-8
    )
    return weights
