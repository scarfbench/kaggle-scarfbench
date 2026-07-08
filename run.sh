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

# On macOS the host filesystem is exposed to the Docker Desktop VM over a FUSE
# share (virtiofs/gRPC-FUSE).  overlay2 — the storage driver the inner DinD
# daemon uses — cannot operate on that share, and inner image builds fail with
# "Read-only file system" / permission errors.  So on macOS we back the DinD
# graph with a named Docker volume (real ext4 inside the VM) instead of a host
# bind mount.  On Linux the bind mount works and keeps the graph inspectable.
DOCKER_GRAPH_VOLUME="${DOCKER_GRAPH_VOLUME:-scarfbench-docker-graph}"
if [ "$(uname -s)" = "Darwin" ]; then
    USE_NAMED_GRAPH_VOLUME=1
else
    USE_NAMED_GRAPH_VOLUME=0
fi

# This standalone repo does not build harbor itself — the prebuilt harbor
# wheel is committed at the repo root and the Dockerfile copies it from the
# build context.  If you need to refresh it, rebuild the wheel in the harbor
# source tree and copy it here manually.
if [ ! -f harbor-0.15.0-py3-none-any.whl ]; then
    echo "[run.sh] ERROR: harbor-0.15.0-py3-none-any.whl not found at repo root." >&2
    echo "[run.sh] The Dockerfile needs this wheel in the build context." >&2
    exit 1
fi

# Build the image from the repo root (Dockerfile lives here).  Set SKIP_BUILD=1
# to reuse an existing image.
if [ "${SKIP_BUILD:-0}" != "1" ] || ! docker image inspect "$IMAGE_NAME" &>/dev/null; then
    echo "[run.sh] Building image $IMAGE_NAME..."
    docker build -t "$IMAGE_NAME" .
fi

# Create output directory.
mkdir -p "$OUTPUT_DIR"

# Force-remove any leftover containers from a previous run of this image.  An
# interrupted or crashed run leaves its container "Up", still holding the DinD
# graph volume.  The `docker volume rm` below then silently no-ops (volume in
# use), and the new run's inner dockerd hangs fighting the old one for the
# boltdb lock ("waiting for response from boltdb open") until it times out.
STALE=$(docker ps -aq --filter "ancestor=$IMAGE_NAME")
if [ -n "$STALE" ]; then
    echo "[run.sh] Removing leftover $IMAGE_NAME containers holding the graph volume..."
    docker rm -f $STALE >/dev/null 2>&1 || true
fi

# Clean up any stale docker graph from a previous failed run.  The DinD
# daemon writes these as root, so a plain rm may fail and leave a corrupted
# overlay2 store behind — which surfaces later as dpkg "No such file or
# directory" errors when building the inner task image.  Fall back to sudo and
# abort if the directory can't be cleared, rather than reusing a bad graph.
if [ "$USE_NAMED_GRAPH_VOLUME" = "1" ]; then
    echo "[run.sh] Recreating DinD graph volume $DOCKER_GRAPH_VOLUME..."
    docker volume rm "$DOCKER_GRAPH_VOLUME" &>/dev/null || true
    docker volume create "$DOCKER_GRAPH_VOLUME" >/dev/null
else
    if [ -d ./docker-graph ]; then
        echo "[run.sh] Removing stale docker-graph directory..."
        rm -rf ./docker-graph 2>/dev/null || sudo rm -rf ./docker-graph
        if [ -d ./docker-graph ]; then
            echo "[run.sh] ERROR: could not remove ./docker-graph (root-owned?)." >&2
            echo "[run.sh] Run: sudo rm -rf $(pwd)/docker-graph" >&2
            exit 1
        fi
    fi
    mkdir -p ./docker-graph
fi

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
    -v "$OUTPUT_DIR":/kaggle/working
)

# Mount the DinD graph: named volume on macOS, host bind mount on Linux.
if [ "$USE_NAMED_GRAPH_VOLUME" = "1" ]; then
    DOCKER_ARGS+=(-v "$DOCKER_GRAPH_VOLUME":/var/lib/docker)
else
    DOCKER_ARGS+=(-v ./docker-graph:/var/lib/docker)
fi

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
