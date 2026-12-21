#!/bin/bash
set -u

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"
export PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"

while true; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting bot..."
    python3 main.py
    EXIT_CODE=$?
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Bot exited with code $EXIT_CODE"
    if [[ $EXIT_CODE -eq 0 ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] Bot stopped cleanly."
        break
    fi
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Restarting in 5 seconds..."
    sleep 5
done
