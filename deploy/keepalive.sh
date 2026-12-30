#!/usr/bin/env bash
# Keep Mizan Studio alive: restarts uvicorn if it ever dies.
# Usage: nohup bash deploy/keepalive.sh > /tmp/mizan-keepalive.log 2>&1 &
cd "$(dirname "$0")/.." || exit 1
while true; do
  if ! curl -fsS -m 3 http://127.0.0.1:12000/api/health >/dev/null 2>&1; then
    echo "[$(date -u +%H:%M:%S)] restarting uvicorn"
    python3 -m uvicorn app.main:app --host 0.0.0.0 --port 12000 >>/tmp/mizan.log 2>&1 &
    sleep 6
  fi
  sleep 20
done
