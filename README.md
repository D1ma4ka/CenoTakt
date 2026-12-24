# CenoTakt · P3

**CenoTakt 2.0 · Этап 3, обученные модели.** Ветка `v2/03-trained-models`. [Результаты и команды](docs/v2/stage3/REPORT.md) · [Веса](models/v3/README.md) · [Протокол](docs/v2/stage3/PROTOCOL.md). Для проверки шести комплектов весов из корня выполните `(cd backend && uv sync --locked --group ml && uv run --no-sync pytest -q tests/test_training.py)`. На продажах FreshRetailNet по MAE выбран CatBoost. В симуляторе по прибыли лидирует risk-2.0. Веб-приложение остаётся на risk-1.0, группа ml для него необязательна.

**CenoTakt 2.0 · Этап 2.** В ветке `v2/02-pricing-simulator` доступны математическая модель risk-2.0 и автономный экономический симулятор. Для новой копии замените имя ветки в команде клонирования ниже на `v2/02-pricing-simulator`. Быстрый пример из корня при установленном uv и Python 3.12

```sh
(cd backend && uv sync --locked && uv run --no-sync python -m app.experiment.store --count 10 --example 2 --summary)
```

[Результаты и команды](docs/v2/stage2/REPORT.md) · [Протокол](docs/v2/stage2/PROTOCOL.md). Симулятор работает на синтетических данных. Действующие предложения веб-приложения по-прежнему формирует P3.

**CenoTakt 2.0 · Этап 1.** Ветка `v2/01-audit-baseline` сохраняет поведение приложения P3. [Аудит и команды проверки](docs/v2/stage1/AUDIT.md) · [Ход работы](docs/PROGRESS.md) · [План](docs/ROADMAP.md). Для повторения аудита подставьте `v2/01-audit-baseline` вместо `p3/integration` в команду клонирования ниже.

Локальный прототип кабинета магазина и витрины по сроку годности. На кассе покупатель платит полную цену. Кэшбэк и стоимость после начисления показаны для демонстрации. Реальных платежей, банковских интеграций и проверки подлинности маркировки нет.

[Обзор](docs/p3/ui/integration-overview.png) · [Мобильная карточка](docs/p3/ui/integration-offer-mobile.png) · [Состояние и проверки](PROJECT_STATUS.md) · [Отчёт модели](docs/p3/backend/PRICING_REPORT.md)

## Первый запуск на Mac или Linux

Нужны Git, uv, Python 3.12 и Node.js 22.12+ с npm. Для новой копии выполните в свободном каталоге

```sh
git clone --branch p3/integration https://github.com/D1ma4ka/CenoTakt.git CenoTakt-P3
cd CenoTakt-P3
./install.sh
(cd backend && .venv/bin/alembic upgrade head && .venv/bin/python -m app.demo_admin)
./start.sh
```

Команда demo_admin запросит новый локальный пароль от восьми символов для логина `demo`. Повторная установка меняет пароль и завершает предыдущие сессии demo. Для обычного повторного запуска достаточно `./start.sh`. Остановка через Ctrl+C или `./stop.sh` из другой вкладки терминала. На Windows есть install.bat, start.bat и stop.bat. Для команд Python и Alembic используйте backend\\.venv\\Scripts. Windows отдельно не проверялась.

- [Кабинет](http://localhost:5173/#overview), [ассортимент](http://localhost:5173/#catalog), [приёмка](http://localhost:5173/#receiving).
- [Витрина без входа](http://localhost:5173/#customer), [партия демомагазина](http://localhost:5173/#customer?batch=1). Для конкретного магазина откройте «Покупатель» из его кабинета.
- [Swagger](http://localhost:8000/docs), [контракт](docs/API.md), [архитектура](docs/ARCHITECTURE.md).

Запуск привязан к компьютеру, порты 5173 и 8000 должны быть свободны. Не публикуйте сервер в сеть. Данные сохраняются в data/cenotakt.sqlite. Для смены пути задайте DATABASE_URL как в [.env.example](.env.example). Перед миграцией P2 остановите приложение, сохраните копию SQLite и применяйте upgrade head сначала к копии. Старый план останется в режиме rules. Возврат возможен через резервную копию и прежний код. Сброс в настройках стирает изменения демомагазина.

## Регистрация и накладные

По умолчанию регистрация выключена. Если нужен отдельный пустой магазин, до запуска создайте в корне приватный .env по образцу .env.example или дополните имеющийся. Задайте CENOTAKT_DEMO_REGISTRATION=1 и собственный непустой CENOTAKT_DEMO_KEY. Для локального HTTP оставьте CENOTAKT_SECURE_COOKIE=0. Не отправляйте .env в Git. Перезапустите сервер. Приглашение понадобится только при регистрации. После показа выключите регистрацию и перезапустите сервер.

В приёмке доступны [образцы](docs/p3/backend/examples/) с фиксированными датами. Чтобы сроки отсчитывались от сегодняшней даты, из корня выполните

```sh
(cd backend && .venv/bin/python -m app.receiving.examples ../.tools/examples)
```

Берите все файлы одного запуска из .tools/examples. Коды уникальны во всей БД. Для чистого повтора используйте отдельную тестовую базу. Поддерживаются только [шаблонные XLSX и PDF](docs/p3/backend/IMPORTS.md) до 5 МиБ. Не загружайте реальные документы.

## Показ за 2–3 минуты

1. Войдите в demo. На чистой базе 540 позиций, 696 партий и 21 148 единиц. Переключите недели и месяцы, откройте «Скоро истекает». Сравните срок, цену и причину расчёта. Выручка и списания основаны на синтетическом журнале.
2. Выйдите, зарегистрируйте магазин с приглашением. В ассортименте откройте «Приёмка». Проверьте delivery.xlsx и подтвердите три упаковки. Повторите с delivery.pdf. Три дубля не увеличат остаток. next.pdf добавит одну упаковку. В bad-count.xlsx есть ошибка.
3. Откройте «Покупатель» и загрузите sample.png. Сверьте партию A с кабинетом. Введите `(01)00000000000017(21)DEMO-C` для партии B. Сравните сроки и суммы. В ассортименте подтвердите переключение на правила и снова проверьте предложение. Полная цена на кассе остаётся прежней.
4. В демомагазине также доступны конструктор, симулятор с CSV, история, аналитика и ручная привязка кодов. [Порядок сканирования](docs/DATA_MATRIX.md).

## Проверки

После установки выполните из корня. Для Alembic нужна подготовленная база. Playwright для интерфейсных тестов использует установленный через Playwright Chromium, для полного прогона по умолчанию Chrome. Можно задать CHROMIUM_PATH с абсолютным путём к системному Chromium.

```sh
(cd backend && .venv/bin/ruff check . ../scripts && .venv/bin/ruff format --check app tests && .venv/bin/pytest -q && .venv/bin/alembic check)
(cd frontend && npm run build && npx playwright install chromium && npm test -- --config playwright.ui.ts)
backend/.venv/bin/python scripts/check.py
```

Сценарии scripts/check.py работают на временной SQLite и свободных портах. Пароль и приглашение создаются только для проверки. [Подробности проверки модели](docs/p3/backend/PRICING_REPORT.md) и [передача серверной части](docs/p3/backend/HANDOFF.md).
