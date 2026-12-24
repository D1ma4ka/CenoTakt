"""Подготовить новый набор весов в отдельном каталоге без замены действующего."""

import argparse
from pathlib import Path
from shutil import copytree

from app.experiment import evaluate_calibrated, precision, precision_context
from app.modules.pricing import release


def train(output: Path):
    # Не продолжаем поверх незавершённого обучения и не заменяем другой выпуск.
    output.mkdir(parents=True, exist_ok=False)
    copytree(release.DEFAULT.parent / "calibrated", output / "calibrated")
    folder = output / "precision"
    folder.mkdir()
    precision_context.fit(folder / "context.json")
    params = precision_context.load(folder / "context.json")
    precision.train_demand(folder, params)
    precision.train_policy(folder, params)
    evaluate_calibrated.evaluate(
        output, "validation", folder / "validation.json", variant="precision"
    )
    evaluate_calibrated.evaluate(
        output, "stress", output / "stress.json", variant="precision"
    )
    return release.load(folder).version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Новый каталог для обучения")
    print("Кандидат", train(parser.parse_args().output))
