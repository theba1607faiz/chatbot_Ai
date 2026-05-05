#!/usr/bin/env bash
# One-shot launcher: deps → Postgres (optional Docker) → FastAPI → train → chat-ui build
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

RUN_DIR="$ROOT/.run"
mkdir -p "$RUN_DIR"

# Load .env for POSTGRES_PORT, OLLAMA_*, etc.
set -a
if [[ -f "$ROOT/.env" ]]; then
  # shellcheck disable=SC1091
  source "$ROOT/.env"
fi
set +a

PG_PORT="${POSTGRES_PORT:-5432}"
API_HOST="${API_HOST:-127.0.0.1}"
API_PORT="${API_PORT:-8000}"
TRAIN_LOAD_EXAMPLES="${TRAIN_LOAD_EXAMPLES:-false}"
SKIP_TRAIN="${SKIP_TRAIN:-0}"
# Full training: schema + jsonb keys + CHATBOT_QUERY_RULES.md chunks + gold SQL (crm_training.py)
if [[ "$TRAIN_LOAD_EXAMPLES" == "1" || "$TRAIN_LOAD_EXAMPLES" == "true" || "$TRAIN_LOAD_EXAMPLES" == "yes" ]]; then
  TRAIN_JSON_BODY='{"load_examples":true,"include_jsonb_keys":true,"load_rules_md":true,"load_gold_sql":true}'
else
  TRAIN_JSON_BODY='{"load_examples":false,"include_jsonb_keys":true,"load_rules_md":true,"load_gold_sql":true}'
fi

UVICORN_PID=""

cleanup() {
  if [[ -n "$UVICORN_PID" ]] && kill -0 "$UVICORN_PID" 2>/dev/null; then
    echo ""
    echo "[run.sh] Stopping API (pid $UVICORN_PID)..."
    kill "$UVICORN_PID" 2>/dev/null || true
    wait "$UVICORN_PID" 2>/dev/null || true
  fi
}

trap cleanup EXIT INT TERM

port_open() {
  local host="$1" port="$2"
  timeout 1 bash -c "echo >/dev/tcp/$host/$port" 2>/dev/null
}

wait_http_ok() {
  local url="$1" label="$2" max="${3:-90}"
  local i=0
  echo "[run.sh] Waiting for $label..."
  while (( i < max )); do
    if curl -sf "$url" >/dev/null; then
      echo "[run.sh] $label is up."
      return 0
    fi
    sleep 1
    (( i++ )) || true
  done
  echo "[run.sh] ERROR: $label did not become ready in time ($url)" >&2
  return 1
}

echo "[run.sh] Project root: $ROOT"

# --- Ollama (required for Vanna) ---
if ! curl -sf "${OLLAMA_BASE_URL:-http://localhost:11434}/api/tags" >/dev/null; then
  echo "[run.sh] ERROR: Ollama is not reachable at ${OLLAMA_BASE_URL:-http://localhost:11434}" >&2
  echo "         Start it with: ollama serve   (and: ollama pull ${OLLAMA_MODEL:-qwen2.5:7b})" >&2
  exit 1
fi
echo "[run.sh] Ollama OK."

# --- PostgreSQL: use existing listener or start Docker Compose ---
if ! port_open "127.0.0.1" "$PG_PORT"; then
  if command -v docker >/dev/null 2>&1 && [[ -f "$ROOT/docker-compose.yml" ]]; then
    echo "[run.sh] Nothing listening on 127.0.0.1:$PG_PORT — starting Docker Postgres..."
    docker compose -f "$ROOT/docker-compose.yml" up -d
    local_i=0
    while (( local_i < 60 )); do
      if port_open "127.0.0.1" "$PG_PORT"; then
        echo "[run.sh] Postgres is accepting connections on port $PG_PORT."
        break
      fi
      sleep 1
      (( local_i++ )) || true
    done
    if ! port_open "127.0.0.1" "$PG_PORT"; then
      echo "[run.sh] ERROR: Postgres still not available on 127.0.0.1:$PG_PORT" >&2
      exit 1
    fi
  else
    echo "[run.sh] ERROR: No server on 127.0.0.1:$PG_PORT and Docker not available." >&2
    echo "         Start Postgres or run: docker compose up -d" >&2
    exit 1
  fi
else
  echo "[run.sh] Postgres already listening on 127.0.0.1:$PG_PORT."
fi

# --- Python ---
if ! command -v python3 >/dev/null 2>&1; then
  echo "[run.sh] ERROR: python3 not found." >&2
  exit 1
fi

echo "[run.sh] Installing Python dependencies..."
python3 -m venv "$ROOT/.venv"
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"
pip install -q --upgrade pip
pip install -q -r "$ROOT/requirements.txt"

# --- Node / chat-ui ---
if ! command -v npm >/dev/null 2>&1; then
  echo "[run.sh] ERROR: npm not found (Node 20+ required)." >&2
  exit 1
fi

echo "[run.sh] Installing chat-ui (npm) and building static bundle..."
( cd "$ROOT/chat-ui" && npm install && npm run build )

# --- FastAPI: start uvicorn, or reuse an already-running Flowvise API on this port ---
# Use 127.0.0.1 for health checks so it works when API_HOST is 0.0.0.0
HEALTH_URL="http://127.0.0.1:${API_PORT}/health"
REUSE_API=0

if port_open "127.0.0.1" "$API_PORT"; then
  if curl -sf "$HEALTH_URL" | grep -qE '"vanna_ready"[[:space:]]*:[[:space:]]*true'; then
    echo "[run.sh] Port $API_PORT is already serving this project (healthy /health) — reusing it, not starting a second uvicorn."
    REUSE_API=1
  else
    echo "[run.sh] ERROR: port $API_PORT is in use by something that is not this Flowvise API (or DB not ready)." >&2
    echo "         Free the port, e.g.:  ss -tlnp | grep ':${API_PORT}'   then kill that PID" >&2
    echo "         Or use another port:  API_PORT=8001 ./run.sh   (and set openchat/.env.local VANNA_API_URL to match)" >&2
    exit 1
  fi
fi

if [[ "$REUSE_API" -eq 0 ]]; then
  echo "[run.sh] Starting FastAPI (uvicorn) on http://${API_HOST}:${API_PORT} ..."
  (
    cd "$ROOT"
    # shellcheck disable=SC1091
    source "$ROOT/.venv/bin/activate"
    exec uvicorn main:app --host "$API_HOST" --port "$API_PORT"
  ) &
  UVICORN_PID=$!
  echo "$UVICORN_PID" >"$RUN_DIR/uvicorn.pid"
  echo "[run.sh] API pid: $UVICORN_PID"
  wait_http_ok "$HEALTH_URL" "FastAPI /health" 90
else
  echo "[run.sh] Skipping new uvicorn — Ctrl+C below only stops the frontend (API keeps running)."
fi

# --- Train Vanna (schema + rules MD + gold SQL + jsonb samples; ~1–3 min) ---
if [[ "$SKIP_TRAIN" == "1" || "$SKIP_TRAIN" == "true" ]]; then
  echo "[run.sh] SKIP_TRAIN=1 — skipping POST /admin/train-schema (use after you already ran full training)."
else
  echo "[run.sh] Training Vanna (schema + rules + gold SQL) — may take a few minutes..."
  if ! curl -sf -X POST "http://127.0.0.1:${API_PORT}/admin/train-schema" \
    -H "Content-Type: application/json" \
    -d "$TRAIN_JSON_BODY" | tee "$RUN_DIR/last_train.json"; then
    echo "[run.sh] WARNING: train-schema request failed (check $RUN_DIR/last_train.json)." >&2
  else
    echo ""
    echo "[run.sh] Training finished (see $RUN_DIR/last_train.json)."
  fi
fi

# --- UI served by FastAPI (/ and /ui) ---
echo ""
echo "[run.sh] UI → http://127.0.0.1:${API_PORT}/"
echo "[run.sh] API → http://${API_HOST}:${API_PORT}   (Vanna + FastAPI)"
if [[ "$REUSE_API" -eq 1 ]]; then
  echo "[run.sh] Reused existing API. Script finished."
  exit 0
fi
echo "[run.sh] Press Ctrl+C to stop the API."
wait "$UVICORN_PID"
