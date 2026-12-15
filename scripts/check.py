"""Полный браузерный прогон на временной SQLite с перезапуском."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from manage import frontend, node, root


def read(path):
    with urlopen("http://127.0.0.1:8000/" + path, timeout=2) as r:
        return json.load(r)


def run(env, phase):
    marker = root / "data/run.token"
    previous = marker.read_text() if marker.exists() else None
    server = subprocess.Popen(
        [sys.executable, root / "scripts/manage.py", "start"], env=env
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                sys.exit(
                    "Запуск невозможен. Остановите локальный экземпляр перед тестами."
                )
            try:
                if (
                    read("openapi.json")["info"]["title"] == "CenoTakt"
                    and server.poll() is None
                    and marker.exists()
                    and marker.read_text() != previous
                ):
                    break
            except OSError:
                pass
            time.sleep(0.15)
        else:
            raise RuntimeError("API не запустился")
        assert server.poll() is None
        # До любых изменений убедиться, что тестовое хранилище инициализировано.
        db = sqlite3.connect(env["DATABASE_URL"].removeprefix("sqlite:///"))
        try:
            assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] >= 60
        finally:
            db.close()
        if phase == "verify":
            state = read("api/v1/overview")
            assert any(p["name"] == "Тест сохранения" for p in state["products"])
            assert state["plan"]["rules"][0]["model"] == "percent"
            assert state["scenarios"][0]["name"] == "Проверка CSV"
            print("Повторный запуск: товар, правила и сценарий сохранены")
        subprocess.run(
            [
                node,
                "node_modules/@playwright/test/cli.js",
                "test",
                "--workers=1",
                "--reporter=line",
                "--grep",
                phase,
            ],
            cwd=frontend,
            env=env,
            check=True,
        )
    finally:
        if server.poll() is None:
            subprocess.run(
                [sys.executable, root / "scripts/manage.py", "stop"], check=True
            )
            server.wait(10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        env = dict(
            os.environ,
            DATABASE_URL="sqlite:///" + folder + "/test.sqlite",
            CENOTAKT_TEST="1",
        )
        run(env, "prepare")
        run(env, "verify")
