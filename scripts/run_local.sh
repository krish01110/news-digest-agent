#!/usr/bin/env bash
# Starts the 6 Python services locally (no Docker) on macOS/Linux. Ctrl+C stops them all.
# Prereqs: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
#          GEMINI_API_KEY in .env (copy .env.example), or LLM_PROVIDER=ollama and
#          EMBEDDING_PROVIDER=ollama with OLLAMA_BASE_URL pointing at a machine that runs it.
# Usage:   ./scripts/run_local.sh
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
python="$root/.venv/bin/python"
[ -x "$python" ] || python="python3"
mkdir -p "$root/logs"

# Load .env (KEY=value lines) so the services see the same settings as Docker Compose.
if [ -f "$root/.env" ]; then
  while IFS='=' read -r key value; do
    value="${value%$'\r'}"
    if [[ "$key" =~ ^[A-Z_]+$ && -n "$value" ]]; then export "$key=$value"; fi
  done < "$root/.env"
fi
export QDRANT_URL="${QDRANT_URL:-:memory:}"  # no Qdrant server needed locally

services=("news-service:8102" "summarizer-service:8103" "sentiment-service:8104" "rag-service:8106" "agent-service:8101" "gateway:8100")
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
