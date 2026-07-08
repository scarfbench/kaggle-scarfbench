# Dockerfile for Kaggle DinD benchmark image — Scarfbench
#
# This image runs Harbor's scarfbench evaluation inside a Docker-in-Docker
# container, producing *.task.json and *.run.json output files for Kaggle's
# benchmark infrastructure.
#
# Build (from this directory):
#   docker build -t scarfbench-kaggle .
#
# Run:
#   docker run --privileged --cgroupns=host \
#     -v ./docker-graph:/var/lib/docker \
#     -v ./outputs:/kaggle/working \
#     --env-file .env \
#     -e TASK_IDENTIFIER=cart-jakarta-to-quarkus \
#     scarfbench-kaggle

FROM ubuntu:24.04

# Prevent interactive prompts during package installation.
ENV DEBIAN_FRONTEND=noninteractive

# ---------------------------------------------------------------------------
# System dependencies
# ---------------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    wget \
    gnupg \
    lsb-release \
    software-properties-common \
    build-essential \
    gcc \
    g++ \
    make \
    python3 \
    python3-pip \
    python3-venv \
    python3-dev \
    iputils-ping \
    net-tools \
    lsof \
    dnsutils \
    git \
    vim \
    jq \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /usr/lib/python3.12/EXTERNALLY-MANAGED

# ---------------------------------------------------------------------------
# Install Docker CE (for DinD)
# ---------------------------------------------------------------------------
RUN install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
       -o /etc/apt/keyrings/docker.asc \
    && chmod a+r /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) \
       signed-by=/etc/apt/keyrings/docker.asc] \
       https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" \
       > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
       docker-ce \
       docker-ce-cli \
       containerd.io \
       docker-buildx-plugin \
       docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/*

# ---------------------------------------------------------------------------
# Install uv + Python dependencies
# ---------------------------------------------------------------------------
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Install harbor from a pre-built wheel.
# Build the wheel first with: uv build --wheel
# Then copy it into the image — avoids depending on the local source tree.
COPY harbor-0.15.0-py3-none-any.whl /tmp/
RUN pip install --ignore-installed /tmp/harbor-0.15.0-py3-none-any.whl && rm /tmp/harbor-0.15.0-py3-none-any.whl

# Install additional dependencies not bundled with harbor.
RUN pip install kaggle-benchmarks litellm>=1.83.14

WORKDIR /app

# ---------------------------------------------------------------------------
# Application files
# ---------------------------------------------------------------------------
COPY entrypoint.sh /app/entrypoint.sh
COPY evaluate.py /app/evaluate.py
COPY proxy_shim.py /app/proxy_shim.py

# Vendored opencode-skills-v3 agent (dropped from the harbor-0.15.0 wheel).
# Selected at runtime via AGENT_IMPORT_PATH=skills_agent.opencode_skills_v3:OpenCodeSkillsV3.
COPY skills_agent/ /app/skills_agent/

# Install the kaggle CLI (used at runtime to download the scarfbench dataset).
RUN pip install kaggle

ENTRYPOINT ["/app/entrypoint.sh"]
