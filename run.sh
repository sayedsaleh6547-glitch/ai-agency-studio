#!/usr/bin/env bash
set -u
PORT="${PORT:-12000}"
pip install -q -r requirements.txt
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 1
