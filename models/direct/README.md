# Прямой выбор ставки · direct-store1-v1

[План проверки](../../docs/v2/direct/PROTOCOL.md) · [Параметры и контрольная сумма](selection.json) · [Результаты подбора](validation.json)

Модель CatBoostClassifier обучена только на синтетических примерах store-1. Предсказывает наиболее вероятную оптимальную ставку для каждой партии на сетке 0–50% с шагом 5 п.п. Цена на кассе сохраняется. В тренировочной выборке эталон ни разу не выбрал 5%, поэтому этот класс отсутствует у классификатора. У модели 25 признаков, 200 деревьев глубины 4. Оба варианта используют один файл весов.

- `direct` выбирает самый вероятный класс каждой партии при наличии всех известных сведений о соседней партии. Независимые решения могут быть невыгодны вместе.
- `guarded` проверяет весь предложенный план по прогнозу risk-2.0. Если ожидаемая выручка после возвратов и выплаты кэшбэка ниже, чем у плана risk-2.0, более чем на 0,5%, используется план risk-2.0. Это порог эксперимента. Фактический результат может быть хуже прогноза.

Из каталога backend после установки `uv sync --locked --group ml` можно запустить пример в Python

```python
from pathlib import Path
from app.experiment.store_world import generate
from app.experiment.train_direct import load, recommend

episode, _ = generate("dev", 2)
models, limit = load(Path("../models/direct"))
print(recommend(episode, models, limit))
```

[Модуль признаков и разметки](../../backend/app/experiment/direct.py) воспроизводит обучение в два процесса. Для нового запуска из backend используйте отдельную папку

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir -p ../data/direct-run
uv run --no-sync python -m app.experiment.direct ../data/direct-run/train.npz
uv run --no-sync python -m app.experiment.train_direct ../data/direct-run/train.npz ../data/direct-run
uv run --no-sync python -m app.experiment.evaluate_direct ../data/direct-run ../models/v3/cashback ../data/direct-run/test.json
uv run --no-sync python -m app.experiment.ambiguity ../data/direct-run/ambiguity.json
```

Для повторной проверки готовых весов замените первый путь в команде evaluate_direct на `../models/direct`. Новый независимый эксперимент потребует других закрытых сценариев. Бинарные файлы после переобучения могут различаться из-за служебных данных.
