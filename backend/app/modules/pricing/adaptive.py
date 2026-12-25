"""Оценка спроса по показаниям счётчика и уже состоявшимся продажам."""

import json
import logging
import os
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from pathlib import Path

import numpy as np

from app.modules.pricing.release import Release

POLICY = "intraday-2"
LOG = logging.getLogger(__name__)
# Зафиксированная до теста валидация c390f15. Нужна для воспроизводимости выпуска.
VALIDATION = "72d674af34079e9b4c29ded2fe81b24f46d4f915e095a59337ed42d76e2792d4"
DEFAULT = Path(__file__).resolve().parents[4] / "models" / "adaptive"


@dataclass(frozen=True)
class TrafficModel:
    release: str
    prior: np.ndarray
    levels: np.ndarray
    weight: int

    def __post_init__(self):
        if (
            self.weight not in (1, 2)
            or self.prior.shape != (3, 3)
            or self.levels.shape != (3,)
            or not np.isfinite(self.prior).all()
            or not np.isfinite(self.levels).all()
            or (self.levels <= 0).any()
            or (self.prior <= 0).any()
            or not np.allclose(self.prior.sum(axis=1), 1, atol=1e-10, rtol=0)
        ):
            raise ValueError("Повреждена калибровка трафика")

    def correction(self, band: int, expected: float, observed: float) -> float:
        """Обновление смеси по эквиваленту покупок без акции с открытия."""
        if (
            not 0 <= band < 3
            or not isfinite(observed)
            or not isfinite(expected)
            or observed < 0
            or expected <= 0
        ):
            raise ValueError("Некорректные наблюдения спроса")
        relative = self.levels / self.levels[band]
        # При дробном числе покупок это приближение пуассоновского правдоподобия.
        score = np.log(self.prior[band]) + self.weight * (
            observed * np.log(relative) - expected * (relative - 1)
        )
        mass = np.exp(score - score.max())
        return float(np.clip(mass @ relative / mass.sum(), 0.5, 2.0))


def read(folder: Path, model: Release, weight: int) -> TrafficModel:
    return decode((folder / "calibration.json").read_bytes(), model, weight)


def decode(raw: bytes, model: Release, weight: int) -> TrafficModel:
    info = json.loads(raw)
    if info["release"] != model.version or info["policy"] != POLICY:
        raise ValueError("Калибровка не соответствует выпуску MLP")
    return TrafficModel(
        model.version,
        np.asarray(info["prior"], dtype=float),
        model.context.traffic,
        weight,
    )


def current(model: Release) -> TrafficModel | None:
    """Повреждённая или несовместимая калибровка не отключает штатную MLP."""
    if os.environ.get("CENOTAKT_INTRADAY_POLICY", POLICY) != POLICY:
        return None
    try:
        manifest = (DEFAULT / "validation.json").read_bytes()
        if sha256(manifest).hexdigest() != VALIDATION:
            raise ValueError("Изменена валидация поправки")
        selected = json.loads(manifest)
        if selected["release"] != model.version:
            return None
        raw = (DEFAULT / "calibration.json").read_bytes()
        if sha256(raw).hexdigest() != selected["calibration_sha256"]:
            raise ValueError("Изменены веса поправки")
        return decode(raw, model, selected["selected_weight"])
    except (OSError, ValueError, TypeError, KeyError) as error:
        LOG.warning(
            "Калибровка трафика недоступна (%s). Сохранена прежняя поправка.",
            type(error).__name__,
        )
        return None
