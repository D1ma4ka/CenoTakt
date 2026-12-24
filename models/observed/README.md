# Модели с данными о трафике и предыдущих акциях · observed-1

Обучены только на синтетических эпизодах. [План](../../docs/v2/observed/PROTOCOL.md) · [Валидация](validation.json) · [Генерация наблюдений](../../backend/app/experiment/observed_world.py). Отдельная исследовательская версия. Источники дополнительных данных в CenoTakt и у X5 не подключены.

## Быстрый пример

Из backend в ветке `v2/03-observed-demand` или в распакованном архиве выполните `uv sync --locked --group ml`, затем `uv run --no-sync pytest -q tests/test_panel.py`. В этом же окружении Python 3.12

```python
from pathlib import Path
from app.experiment.observed_world import sample
from app.experiment.panel_models import load, decisions

episode, panel, _ = sample("dev", 2)
models = load(Path("../models/observed"))
for name, (rates, sales) in decisions(episode, panel, models).items():
    print(name, rates, sales)
```

Результат — ставки в процентах и ожидаемые продажи до возвратов в порядке партий. Правила применимы только к сетке и параметрам store-1. Без панели используйте прежние версии. Некорректная или отсутствующая панель приводит к ошибке входа.

## Обучение и повтор проверки

Выполняйте из backend. Переобучение в отдельной папке сохранит исходные веса. Для сравнения с прежними стратегиями нужны папки models/v3/cashback и models/direct. Все прогоны используют локальный CPU.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir -p ../data/panel-run
uv run --no-sync python -m app.experiment.panel_models ../data/panel-run/observed
uv run --no-sync python -m app.experiment.evaluate_panel ../data/panel-run validation ../data/panel-run/validation.json
uv run --no-sync python -m app.experiment.evaluate_panel ../models stress ../data/panel-run/stress.json
uv run --no-sync python -m app.experiment.evaluate_panel ../models test ../data/panel-run/test.json
uv run --no-sync python -m app.experiment.panel_size ../models/observed ../data/panel-run/size.json
uv run --no-sync python -m app.experiment.panel_size ../models/observed ../data/panel-run/pilot-size.json --split pilot_size
uv run --no-sync python -m app.experiment.panel_size ../models/observed ../data/panel-run/pilot-24.json --split pilot_24
```

Первые две команды Python обучают и проверяют новые экземпляры. Остальные проверяют зафиксированные веса. Последняя воспроизводит объём наблюдений для 24 магазинов. [Отчёт и ограничения](../../docs/v2/observed/REPORT.md). Повторять разбиения можно для воспроизводимости. Для нового выбора параметров нужен отдельный закрытый тест.

Линейная регрессия и MLP хранятся в NPZ без pickle вместе с параметрами стандартизации. Два CatBoost используют CBM. Перед загрузкой проверяются схема, версия и контрольная сумма. Математический вариант не имеет весов. Прямой и ограниченный варианты используют один классификатор с разными правилами выбора совместного плана.
