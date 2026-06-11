#!/bin/bash
# Local test script for the scarfbench Kaggle DinD benchmark image.
#
# Prerequisites:
#   1. kaggle-benchmarks installed (pip install kaggle-benchmarks)
#      OR a valid .env file with Model Proxy credentials
#   2. Docker running locally
#   3. Harbor wheel built: uv build --wheel
#   4. The image built: docker build -t scarfbench-kaggle -f kaggle/Dockerfile .
#
# Usage:
#   ./kaggle/run.sh [TASK_IDENTIFIER] [MODEL] [AGENT_NAME]
#
# Examples:
#   ./kaggle/run.sh cart-jakarta-to-quarkus
#   ./kaggle/run.sh cart-jakarta-to-quarkus google/gemini-3-flash-preview
#   ./kaggle/run.sh cart-jakarta-to-quarkus anthropic/claude-haiku-4-5 scarfbench-solution

set -euo pipefail

IMAGE_NAME="${IMAGE_NAME:-scarfbench-kaggle}"
TASK_IDENTIFIER="${1:-cart-jakarta-to-quarkus}"
LLM_DEFAULT="${2:-}"
AGENT_NAME="${3:-}"
OUTPUT_DIR="${OUTPUT_DIR:-./outputs}"
ENV_FILE=".env"

# Build the image if it doesn't exist.
if ! docker image inspect "$IMAGE_NAME" &>/dev/null; then
    echo "[run.sh] Building harbor wheel..."
    uv build --wheel
    echo "[run.sh] Building image $IMAGE_NAME..."
    docker build -t "$IMAGE_NAME" -f kaggle/Dockerfile .
fi

# Create output directory.
mkdir -p "$OUTPUT_DIR"

# Clean up any stale docker graph from a previous failed run.
if [ -d ./docker-graph ]; then
    echo "[run.sh] Removing stale docker-graph directory..."
    rm -rf ./docker-graph
fi
mkdir -p ./docker-graph

# ---------------------------------------------------------------------------
# Refresh Kaggle Model Proxy credentials if kaggle-benchmarks is available.
# This auto-generates a fresh .env file so we don't hit expired-token errors.
# ---------------------------------------------------------------------------
if command -v kaggle &>/dev/null && kaggle benchmarks &>/dev/null 2>&1; then
    echo "[run.sh] Refreshing Kaggle Model Proxy credentials..."
    kaggle benchmarks auth --env-file "$ENV_FILE" 2>/dev/null || {
        echo "[run.sh] WARNING: kaggle benchmarks auth failed, using existing .env"
    }
fi

# Build docker run args.
DOCKER_ARGS=(
    --privileged
    --cgroupns=host
    -v ./docker-graph:/var/lib/docker
    -v "$OUTPUT_DIR":/kaggle/working
)

# Pass .env if it exists (provides MODEL_PROXY_URL, MODEL_PROXY_API_KEY, etc.)
if [ -f "$ENV_FILE" ]; then
    DOCKER_ARGS+=(--env-file "$ENV_FILE")
else
    echo "[run.sh] WARNING: No .env file found at $ENV_FILE"
    echo "[run.sh] Set MODEL_PROXY_URL and MODEL_PROXY_API_KEY via -e flags or create .env"
fi

DOCKER_ARGS+=(
    -e "TASK_IDENTIFIER=$TASK_IDENTIFIER"
)

# Override model if specified.
if [ -n "$LLM_DEFAULT" ]; then
    DOCKER_ARGS+=(-e "LLM_DEFAULT=$LLM_DEFAULT")
fi

# Override agent if specified.
if [ -n "$AGENT_NAME" ]; then
    DOCKER_ARGS+=(-e "AGENT_NAME=$AGENT_NAME")
fi

echo "[run.sh] Running task: $TASK_IDENTIFIER"
echo "[run.sh] Output directory: $OUTPUT_DIR"

docker run "${DOCKER_ARGS[@]}" "$IMAGE_NAME"

echo ""
echo "[run.sh] Container exited. Checking output files:"
ls -la "$OUTPUT_DIR"/*.task.json "$OUTPUT_DIR"/*.run.json 2>/dev/null || echo "[run.sh] No output files found."
