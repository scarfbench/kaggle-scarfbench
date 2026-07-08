#!/bin/bash
# Entrypoint for Kaggle DinD benchmark image.
# Starts the Docker-in-Docker daemon, then runs the evaluation script.
set -euo pipefail

# Start dockerd in the background (required for Harbor's Docker environments
# to run inside this container).  Use Google's registry mirror to avoid
# Docker Hub unauthenticated pull rate limits (429 Too Many Requests).
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{
  "registry-mirrors": ["https://mirror.gcr.io"]
}
EOF
dockerd &>/var/log/dockerd.log &

# Wait for dockerd to be ready (up to 60 seconds).
echo "[entrypoint] Waiting for dockerd to start..."
for i in $(seq 1 60); do
    if docker info &>/dev/null; then
        echo "[entrypoint] dockerd is ready."
        break
    fi
    if [ "$i" -eq 60 ]; then
        echo "[entrypoint] ERROR: dockerd failed to start within 60s" >&2
        cat /var/log/dockerd.log >&2
        exit 1
    fi
    sleep 1
done

# ---------------------------------------------------------------------------
# Validate credentials before proceeding.
# ---------------------------------------------------------------------------
if [ -z "${MODEL_PROXY_API_KEY:-}" ] && [ -z "${OPENAI_API_KEY:-}" ]; then
    echo "[entrypoint] ERROR: No API credentials available." >&2
    echo "[entrypoint] Provide one of:" >&2
    echo "[entrypoint]   1. --env-file with MODEL_PROXY_API_KEY + MODEL_PROXY_URL" >&2
    echo "[entrypoint]   2. -e OPENAI_API_KEY=... [-e OPENAI_BASE_URL=...]  (direct, no proxy)" >&2
    exit 1
fi

if [ -n "${MODEL_PROXY_EXPIRY_TIME:-}" ]; then
    expiry_epoch=$(date -d "${MODEL_PROXY_EXPIRY_TIME}" +%s 2>/dev/null || echo "0")
    now_epoch=$(date +%s)
    if [ "$now_epoch" -gt "$expiry_epoch" ] 2>/dev/null; then
        echo "[entrypoint] WARNING: MODEL_PROXY_API_KEY expired at ${MODEL_PROXY_EXPIRY_TIME}" >&2
        echo "[entrypoint] The Kaggle model proxy will likely reject it. Refresh your .env." >&2
    fi
fi

# ---------------------------------------------------------------------------
# Download the scarfbench dataset from Kaggle (if not already present).
# Inside a Kaggle instance, ~/.kaggle/kaggle.json is auto-provisioned.
# Outside Kaggle, set KAGGLE_USERNAME and KAGGLE_KEY env vars.
# ---------------------------------------------------------------------------
if [ ! -d "/app/dataset/scarfbench" ]; then
    echo "[entrypoint] Downloading scarfbench dataset from Kaggle..."
    kaggle datasets download -d bridgetmcginn/scarfbench -p /tmp/scarfbench --unzip
    mkdir -p /app/dataset
    mv /tmp/scarfbench /app/dataset/scarfbench
    rm -rf /tmp/scarfbench
    echo "[entrypoint] Dataset ready at /app/dataset/scarfbench/"
else
    echo "[entrypoint] Dataset already present at /app/dataset/scarfbench/"
fi

# ---------------------------------------------------------------------------
# Model-Proxy interposer (proxy_shim.py)
#
# Works around several proxy/agent quirks without waiting on upstream fixes
# All agents that need it point their base URL at the shim;
# it applies a per-path transform and forwards the rest.
#   - /anthropic: hoist an in-array role:system message to the top-level
#     ``system`` field, and strip integer schema keywords, so Claude Code's
#     requests stop 400ing.
#   - /openapi:  re-inject the provider prefix codex strips from the model;
#     capture/restore the gemini ``thought_signature`` the proxy smuggles into
#     tool-call arguments (which OpenAI-protocol agents drop, causing a 400 on
#     the next tool turn); and, on /chat/completions, de-stream upstream to
#     re-emit ``choices``-bearing SSE chunks (opencode's Zod schema needs them)
#     and floor max_tokens so thinking models don't return empty completions.
#
# The shim binds 0.0.0.0:$SHIM_PORT in THIS (outer) container.  The agent runs
# in the inner task container and reaches the shim via the docker bridge
# gateway; evaluate.py points that agent's base URL at host.docker.internal
# and adds a compose override mapping host.docker.internal -> host-gateway on
# the task container.  Disable with USE_PROXY_SHIM=0.
# ---------------------------------------------------------------------------
export SHIM_PORT="${SHIM_PORT:-8787}"
if [ "${USE_PROXY_SHIM:-1}" != "0" ] && [ -n "${MODEL_PROXY_URL:-}" ]; then
    export SHIM_FULL_MODEL="${SHIM_FULL_MODEL:-${LLM_DEFAULT:-google/gemini-3-flash-preview}}"
    echo "[entrypoint] Starting proxy_shim on 0.0.0.0:$SHIM_PORT (full model: $SHIM_FULL_MODEL)..."
    PYTHONUNBUFFERED=1 python3 /app/proxy_shim.py &>/var/log/proxy_shim.log &

    # Wait for the shim's /healthz (up to 15s).
    shim_ready=0
    for i in $(seq 1 30); do
        if curl -fsS "http://127.0.0.1:$SHIM_PORT/healthz" &>/dev/null; then
            echo "[entrypoint] proxy_shim is ready."
            shim_ready=1
            break
        fi
        sleep 0.5
    done
    if [ "$shim_ready" != "1" ]; then
        echo "[entrypoint] WARNING: proxy_shim did not become ready; agents will" >&2
        echo "[entrypoint] fall back to the proxy directly. Shim log:" >&2
        cat /var/log/proxy_shim.log >&2 || true
        export USE_PROXY_SHIM=0
    fi
fi

# ---------------------------------------------------------------------------
# Run the evaluation script.
#
# Required env vars:
#   TASK_IDENTIFIER   - Which scarfbench task to run (e.g. cart-jakarta-to-quarkus)
#   MODEL_PROXY_API_KEY or OPENAI_API_KEY - LLM credentials
#
# Optional env vars:
#   AGENT_IMPORT_PATH - Custom agent (e.g. "my_agent:MyAgent")
#   LLM_DEFAULT       - Model to use (default: google/gemini-3-flash-preview)
#   MODEL_PROXY_URL    - Kaggle Model Proxy URL (set automatically on Kaggle)
# ---------------------------------------------------------------------------
cd /app
PYTHONUNBUFFERED=1 uv run /app/evaluate.py
