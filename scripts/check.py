"""Полный браузерный прогон на временной SQLite с перезапуском."""

import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener

from manage import backend, frontend, node


def free_port(preferred=0):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def run(env, phase):
    frontend_url = env["CENOTAKT_UI_URL"]
    api_url = env["CENOTAKT_API_URL"]
    cookies = CookieJar()
    browser = build_opener(HTTPCookieProcessor(cookies))

    def call(path, body=None):
        headers = {"Content-Type": "application/json", "Origin": frontend_url}
        req = Request(
            api_url + "/api/v1/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        with browser.open(req, timeout=15) as result:
            return json.load(result)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend,
        env=env,
        check=True,
    )
    with ExitStack() as stack:
        services = []
        for folder, command in (
            (
                backend,
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--port",
                    api_url.split(":")[-1],
                ],
            ),
            (
                frontend,
                [
                    node,
                    "node_modules/vite/bin/vite.js",
                    "--port",
                    frontend_url.split(":")[-1],
                ],
            ),
        ):
            child = subprocess.Popen(command, cwd=folder, env=env)
            stack.callback(stop, child)
            services.append(child)
        for _ in range(150):
            if any(child.poll() is not None for child in services):
                raise RuntimeError("Остановился тестовый процесс")
            try:
                with browser.open(api_url + "/openapi.json", timeout=2) as r:
                    schema = json.load(r)
                with browser.open(frontend_url, timeout=2) as r:
                    if (
                        schema["info"]["title"] == "CenoTakt"
                        and b"CenoTakt" in r.read()
                    ):
                        break
            except OSError:
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("API или клиент не запустился")
        assert all(child.poll() is None for child in services)
        for endpoint in (
            "auth/register",
            "auth/login",
            "auth/me",
            "auth/logout",
            "overview",
            "products",
            "pricing/mode",
            "customer",
            "customer/scan",
            "imports/preview",
            "imports/confirm",
        ):
            assert "/api/v1/" + endpoint in schema["paths"], endpoint
        db = sqlite3.connect(env["DATABASE_URL"].removeprefix("sqlite:///"))
        try:
            assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] >= 60
        finally:
            db.close()
        if phase == "prepare":
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import os; from app.demo_admin import Session, engine, set_password\n"
                        "with Session(engine) as db: set_password(db, os.environ['CENOTAKT_TEST_PASSWORD'])"
                    ),
                ],
                cwd=backend,
                env=env,
                check=True,
            )
        session = call(
            "auth/login", {"login": "demo", "password": env["CENOTAKT_TEST_PASSWORD"]}
        )
        assert session["store"]["slug"] == "demo" and list(cookies)
        assert call("auth/me")["store"]["id"] == session["store"]["id"]
        state = call("overview")
        if phase == "verify":
            assert any(p["name"] == "Тест сохранения" for p in state["products"])
            assert state["plan"]["rules"][0]["model"] == "percent"
            assert state["pricing_mode"] == "rules"
            assert state["scenarios"][0]["name"] == "Проверка CSV"
            print("Повторный запуск: товар, режим, правила и сценарий сохранены")
        subprocess.run(
            [
                node,
                "node_modules/@playwright/test/cli.js",
                "test",
                "flow.spec.ts",
                "--workers=1",
                "--reporter=line",
                "--grep",
                phase,
            ],
            cwd=frontend,
            env=dict(
                env,
                CENOTAKT_TEST_COOKIES=json.dumps(
                    [
                        {
                            "name": c.name,
                            "value": c.value,
                            "url": frontend_url,
                            "httpOnly": True,
                        }
                        for c in cookies
                    ]
                ),
                CENOTAKT_TEST_CSRF=session["csrf_token"],
            ),
            check=True,
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        ui_port = free_port(5173)
        api_port = free_port()
        while api_port == ui_port:
            api_port = free_port()
        env = dict(
            os.environ,
            DATABASE_URL="sqlite:///" + folder + "/test.sqlite",
            CENOTAKT_TEST="1",
            CENOTAKT_EXAMPLES=folder + "/examples",
            CENOTAKT_DEMO_REGISTRATION="1",
            CENOTAKT_DEMO_KEY=secrets.token_hex(18),
            CENOTAKT_TEST_PASSWORD=secrets.token_hex(16) + "X9!",
            CENOTAKT_SECURE_COOKIE="0",
            CENOTAKT_UI_URL=f"http://127.0.0.1:{ui_port}",
            CENOTAKT_API_URL=f"http://127.0.0.1:{api_port}",
        )
        subprocess.run(
            [sys.executable, "-m", "app.receiving.examples", env["CENOTAKT_EXAMPLES"]],
            env=env,
            cwd=backend,
            check=True,
        )
        run(env, "prepare")
        run(env, "verify")
