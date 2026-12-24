# Калибровка при объёме истории 24 магазинов · calibrated-1

[План](../../docs/v2/calibration/PROTOCOL.md) · [Валидация](validation.json) · [Отчёт](../../docs/v2/calibration/REPORT.md) · [Код](../../backend/app/experiment/calibrated.py)

Только для синтетического эксперимента store-1. Эта версия ожидает для каждой ставки 0, 30 и 50% агрегаты продаж за 224 магазино-дня и положительные счётчики посещений. Партии и ограничения проверяет `panel_pricing.describe`. Несовместимые данные вызывают исключение. Алгоритм приложения не меняется.

## Проверка готовых моделей

В репозитории или распакованном архиве из каталога `backend`, Python 3.12 и uv

```sh
uv sync --locked --group ml
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
uv run --no-sync pytest -q tests/test_calibrated.py tests/test_panel.py
uv run --no-sync python -m app.experiment.evaluate_calibrated ../models test /tmp/calibrated-test.json
```

Пример расчёта на одном обучающем эпизоде

```python
from pathlib import Path
from app.experiment.calibrated import decisions, load, sample

episode, panel, _ = sample("calibration", 4)
models = load(Path("../models/calibrated"))
for name, (rates, sales) in decisions(episode, panel, models).items():
    print(name, rates, sales)
```

Результат содержит ставки в процентах и ожидаемые продажи до возвратов в порядке партий. Линейная регрессия и MLP хранятся в NPZ без pickle. Две модели CatBoost используют CBM. Схемы и контрольные суммы проверяются при загрузке. Все шесть методов используют параметры из `calibration.json`. У математического варианта нет своего регрессора. Варианты с прямым выбором ставки и проверкой выручки делят один классификатор.

## Повтор обучения без перезаписи исходных весов

Из `backend` в том же окружении выполните следующие команды. Временный каталог сохранится по пути, который выведет последняя команда.

```sh
run=$(mktemp -d)
cp -R ../models/observed "$run/observed"
uv run --no-sync python -m app.experiment.calibrated "$run/calibrated"
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" validation "$run/calibrated/validation.json"
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" stress "$run/stress.json"
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" test "$run/test.json"
echo "$run"
```

Генератор заново создаёт наблюдения с фиксированными начальными значениями. Тестовые результаты уже опубликованы. Для новой настройки параметров потребуется отдельная проверочная выборка.
