"""Локальный запуск без фоновых служб и поиска процессов по имени."""

import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
backend = root / "backend"
frontend = root / "frontend"
marker = root / "data" / "run.token"
windows = os.name == "nt"
binary = "node.exe" if windows else "node"
node = root / ".tools" / binary
if not node.exists():
    node = shutil.which(binary)
npm = shutil.which("npm.cmd" if windows else "npm")
local_npm = root / ".tools" / "package" / "bin" / "npm-cli.js"


def install():
    if not node or not (npm or local_npm.exists()):
        sys.exit("Установите Node.js 22.12+ с npm")
    subprocess.run(["uv", "sync", "--locked"], cwd=backend, check=True)
    command = [node, local_npm] if local_npm.exists() else [npm]
    subprocess.run(
        [*command, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True
    )


def stop():
    if not marker.exists():
        print("Нет активного запуска")
        return
    token = marker.read_text()
    marker.with_suffix(".stop").write_text(token)
    for _ in range(100):
        if not marker.exists():
            print("Приложение остановлено")
            return
        time.sleep(0.1)
    sys.exit("Не получено подтверждение остановки. Проверьте окно запуска.")


def start():
    if not node or not (frontend / "node_modules/vite/bin/vite.js").exists():
        sys.exit("Выполните первоначальную установку")
    for port in (8000, 5173):
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"Порт {port} занят. Повторный запуск отменён.")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=backend, check=True
    )
    token = secrets.token_hex(16)
    marker.write_text(token)
    halt = marker.with_suffix(".stop")
    children = []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=backend,
            )
        )
        children.append(
            subprocess.Popen([node, "node_modules/vite/bin/vite.js"], cwd=frontend)
        )
        print("CenoTakt · http://localhost:5173 · Ctrl+C для остановки", flush=True)
        while True:
            if halt.exists() and halt.read_text() == token:
                break
            if any(child.poll() is not None for child in children):
                sys.exit("Один из процессов завершился")
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if marker.exists() and marker.read_text() == token:
            marker.unlink()
            halt.unlink(missing_ok=True)


if __name__ == "__main__":
    {"install": install, "start": start, "stop": stop}[sys.argv[1]]()
