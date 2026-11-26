#!/usr/bin/env bash
# Starts all 5 services locally (no Docker) on macOS/Linux. Ctrl+C stops them all.
# Prereqs: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
#          Ollama running with the model pulled (ollama pull llama3.2:3b), or
#          OLLAMA_BASE_URL pointing at a machine that has it.
# Usage:   ./scripts/run_local.sh
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
python="$root/.venv/bin/python"
[ -x "$python" ] || python="python3"
mkdir -p "$root/logs"

services=("news-service:8102" "summarizer-service:8103" "sentiment-service:8104" "agent-service:8101" "gateway:8100")
pids=()
trap 'kill "${pids[@]}" 2>/dev/null' EXIT INT TERM

for entry in "${services[@]}"; do
  name="${entry%%:*}"; port="${entry##*:}"
  "$python" -m uvicorn app.main:app --port "$port" --app-dir "$root/services/$name" \
    > "$root/logs/$name.log" 2>&1 &
  pids+=($!)
  echo "Started $name on http://localhost:$port/docs (log: logs/$name.log)"
done

wait
