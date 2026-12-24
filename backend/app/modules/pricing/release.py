"""Загрузка проверенной MLP без библиотек обучения и без десериализации pickle."""

import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile

import numpy as np

from app.experiment import precision_context as pc
from app.modules.pricing.response import FEATURES, SHRINK, Weights

DEFAULT = Path(__file__).resolve().parents[4] / "models" / "precision"
FILES = ("validation.json", "direct.json", "context.json", "mlp.json", "mlp.npz")
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Release:
    version: str
    context: pc.Parameters
    model: Weights


def load(folder: Path) -> Release:
    validation, direct, context, meta, weights = [
        (folder / name).read_bytes() for name in FILES
    ]
    report = json.loads(validation)
    selected = report["manifests"]
    spec = json.loads(meta)
    policy = json.loads(direct)
    if (
        report["split"] != "validation"
        or report["version"] != pc.VERSION
        or report["selection"]["profit"] != "mlp"
        or selected["precision/mlp.json"] != sha256(meta).hexdigest()
        or selected["precision/direct.json"] != sha256(direct).hexdigest()
        or policy["task"] != pc.VERSION
        or policy["shrink"] != SHRINK
        or policy["context_sha256"] != sha256(context).hexdigest()
        or spec["sha256"] != sha256(weights).hexdigest()
        or spec["task"] != pc.VERSION
        or spec["model"] != "mlp-1.0"
        or spec["layers"] != 3
        or tuple(spec["features"]) != FEATURES
    ):
        raise ValueError("Несовместимый выпуск MLP")
    with np.load(BytesIO(weights), allow_pickle=False) as archive:
        arrays = dict(archive)
    sizes = [len(FEATURES), 64, 32, 1]
    shapes = {"mean": (sizes[0],), "scale": (sizes[0],)}
    for i, (start, end) in enumerate(pairwise(sizes)):
        shapes[f"weight{i}"] = (start, end)
        shapes[f"bias{i}"] = (end,)
    if any(
        arrays[k].shape != shape or not np.isfinite(arrays[k]).all()
        for k, shape in shapes.items()
    ) or np.any(arrays["scale"] <= 0):
        raise ValueError("Повреждены параметры MLP")
    version = f"{pc.VERSION}/mlp-1.0/{sha256(meta + direct).hexdigest()[:12]}"
    return Release(
        version, pc.parameters(json.loads(context)), Weights(arrays, FEATURES, spec)
    )


@lru_cache(maxsize=2)
def _load(folder, stamps):
    return load(folder)


def current():
    configured = os.environ.get("CENOTAKT_MODEL_RELEASE")
    if configured == "off":
        return None
    folder = Path(configured) if configured else DEFAULT
    try:
        stamps = tuple((folder / f).stat().st_mtime_ns for f in FILES)
        return _load(folder, stamps)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        BadZipFile,
        EOFError,
    ) as error:
        LOG.warning(
            "Выпуск MLP недоступен (%s). Используется risk-1.0", type(error).__name__
        )
        return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=DEFAULT)
    print(load(parser.parse_args().folder).version)
