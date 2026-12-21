"""Два отдельных локальных процесса с одной временной SQLite."""

import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import httpx2

from app.receiving.examples import make

BACKEND = Path(__file__).resolve().parents[1]


@contextmanager
def serve(env, port):
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        cwd=BACKEND,
        env=env,
    )
    try:
        for _ in range(200):
            assert child.poll() is None
            try:
                if httpx2.get(f"http://127.0.0.1:{port}/", trust_env=False).is_success:
                    break
            except httpx2.ConnectError:
                pass
            time.sleep(0.1)
        else:
            raise TimeoutError("Не запущен сервер")
        yield
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=15)


def test_restart(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    make(tmp_path, date.today())
    key = secrets.token_urlsafe()
    demo = secrets.token_urlsafe()
    env = dict(
        os.environ,
        DATABASE_URL=f"sqlite:///{tmp_path / 'restart.sqlite'}",
        CENOTAKT_DEMO_REGISTRATION="1",
        CENOTAKT_DEMO_KEY=key,
        CENOTAKT_SECURE_COOKIE="0",
        CENOTAKT_TEST_PASSWORD=demo,
    )

    def run(*cmd):
        subprocess.run([sys.executable, *cmd], env=env, cwd=BACKEND, check=True)

    run("-m", "alembic", "upgrade", "head")
    run("-m", "alembic", "check")
    run(
        "-c",
        "import os; from app.demo_admin import Session,engine,set_password\nwith Session(engine) as db: set_password(db, os.environ['CENOTAKT_TEST_PASSWORD'])",
    )
    url = f"http://127.0.0.1:{port}/api/v1/"
    with httpx2.Client(
        base_url=url,
        trust_env=False,
        timeout=15,
        headers={"Origin": "http://localhost:5173"},
    ) as c:
        with serve(env, port):
            assert c.post(
                "auth/login", json={"login": "demo", "password": demo}
            ).is_success
            times = []
            for _ in range(3):
                start = time.perf_counter()
                response = c.get("overview")
                times.append(round(time.perf_counter() - start, 3))
                assert response.json()["counts"]["skus"] == 540
            print("GET overview, с", times, response.json()["counts"])
            data = {
                "store_name": "Синтетика",
                "address": "Тест",
                "login": secrets.token_hex(8),
                "password": secrets.token_urlsafe(),
                "registration_key": key,
            }
            r = c.post("auth/register", json=data)
            assert r.status_code == 201
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            slug = r.json()["store"]["slug"]

            def preview(name):
                return c.post(
                    "imports/preview",
                    files={"file": (name, (tmp_path / name).read_bytes())},
                ).json()["preview_id"]

            first = {"preview_id": preview("delivery.pdf")}
            assert c.post("imports/confirm", json=first).json()["added_units"] == 3
            old = c.get("overview").json()
        with serve(env, port):
            assert c.get("auth/me").json()["store"]["slug"] == slug
            assert c.post("imports/confirm", json=first).json()["replayed"]
            result = c.post(
                "imports/confirm", json={"preview_id": preview("delivery.xlsx")}
            ).json()
            assert result["duplicates"] == 3 and not result["added_units"]
            assert c.get("overview").json()["products"] == old["products"]
            scan = c.post(
                "customer/scan",
                json={"store": slug, "code": "(01)00000000000017(21)DEMO-A"},
            ).json()
            assert scan["batch_id"] == old["products"][0]["batches"][0]["id"]
