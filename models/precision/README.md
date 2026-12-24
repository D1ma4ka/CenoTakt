# Прогноз спроса и выбор ставки · precision-1

[План](../../docs/v2/precision/PROTOCOL.md) · [Результаты проверки](../../docs/v2/precision/REPORT.md) · [Валидация](validation.json) · [Обучение](../../backend/app/experiment/precision.py)

Исследовательская версия для синтетических сценариев store-1. Предыдущая версия [calibrated-1](../calibrated/README.md) сохранена для сравнения. Модели не подключены к приложению. Для подготовки окружения из каталога `backend` с Python 3.12 и uv выполните

```sh
uv sync --locked --group ml
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
uv run --no-sync pytest -q tests/test_precision.py tests/test_calibrated.py tests/test_panel.py tests/test_store_world.py tests/test_training.py
```

## Выбор ставки

В том же каталоге выполните код в `uv run --no-sync python`

```python
from pathlib import Path
from app.experiment import precision

models = precision.load(Path("../models/precision"))
episode, panel, _ = precision.sample("dev", 4)
for name, (rates, sales) in precision.decisions(episode, panel, models).items():
    print(name, rates, sales)
```

На вход поступают одна или две партии одного товара, история до решения, продажи за 224 магазино-дня для каждой ставки 0, 30 и 50% и положительные счётчики трафика. Текущий день и несопоставимые прошлые продажи исключаются из дополнительной истории. Результат — ставки кэшбэка в процентах и ожидаемое количество проданных единиц до возвратов в порядке партий. Проверки условий серии store-1 выполняет `panel_pricing.describe`. При несовместимой панели расчёт прерывается.

Файл `context.json` хранит календарные коэффициенты, распределение отклика на акцию и оценку трафика. Они общие для всех стратегий. Три регрессора корректируют прогноз дополнительного спроса. Линейная регрессия и MLP хранятся в NPZ без pickle. Регрессор и классификатор CatBoost хранятся в CBM. Две стратегии используют один классификатор, у одной действует дополнительная проверка ожидаемой выручки. Математический вариант обходится без регрессора. Схемы и контрольные суммы проверяются при загрузке. Команда сравнения сверяет версии обоих наборов весов с зафиксированной валидацией.

## Воспроизведение

Для проверки сохранённых моделей без обучения и повторения независимой диагностики используйте

```sh
out=$(mktemp -d)
uv run --no-sync python -m app.experiment.evaluate_calibrated ../models test "$out/test.json" --variant precision
uv run --no-sync python -m app.experiment.precision_world "$out/diagnostic.json"
echo "$out"
```

Для нового экземпляра моделей без перезаписи прежних файлов выполните из `backend` в том же окружении

```sh
run=$(mktemp -d)
cp -R ../models/calibrated "$run/calibrated"
uv run --no-sync python -m app.experiment.precision_context "$run/precision/context.json"
uv run --no-sync python -m app.experiment.precision "$run/precision"
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" validation "$run/precision/validation.json" --variant precision
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" stress "$run/stress.json" --variant precision
uv run --no-sync python -m app.experiment.evaluate_calibrated "$run" test "$run/test.json" --variant precision
echo "$run"
```

Примеры рассчитаны на CPU. Повтор с этими же начальными значениями генератора служит для проверки воспроизводимости. Для нового выбора параметров потребуется отдельная независимая выборка.
