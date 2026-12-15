#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec backend/.venv/bin/python scripts/manage.py start
