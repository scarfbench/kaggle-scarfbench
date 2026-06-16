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
# Kaggle Model Proxy streaming fix
#
# The Kaggle Model Proxy returns chat.completion.chunk objects missing the
# ``choices`` field.  OpenCode-based agents handle this automatically by
# injecting a streaming proxy into the task container at runtime.  Other
# agents (Claude Code, Aider, etc.) use different API protocols and are
# unaffected.
#
# NOTE: The streaming proxy runs INSIDE the task container (not here in the
# outer DinD container) because the agent runs in the inner container and
# 127.0.0.1 is not shared between the two.
# ---------------------------------------------------------------------------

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
