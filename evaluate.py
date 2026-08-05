"""Scarfbench evaluation script for Kaggle DinD benchmark images.

Uses Harbor's Trial API to run individual scarfbench tasks and the
kaggle-benchmarks SDK to emit the required output files (*.task.json,
*.run.json) to /kaggle/working.

Usage (inside the DinD container):
    TASK_IDENTIFIER=cart-jakarta-to-quarkus uv run evaluate.py

Environment variables:
    TASK_IDENTIFIER   - Scarfbench task name (directory name under /app/dataset/scarfbench/)
    AGENT_IMPORT_PATH - Optional import path for a custom agent (e.g. "my_agent:MyAgent")
    AGENT_NAME        - Optional Harbor agent name (e.g. "claude-code", "aider")
    MODEL_PROXY_URL   - Kaggle Model Proxy base URL
    MODEL_PROXY_API_KEY - Kaggle Model Proxy API key
    LLM_DEFAULT       - Default model identifier (e.g. "google/gemini-3-flash-preview")
    LLMS_AVAILABLE    - Comma-separated list of available models

Using a custom agent:
    There are two ways to use your own agent instead of the default opencode-skills-v3:

    1. AGENT_NAME - Use any built-in Harbor agent by name.  No Python code needed.
       Example:
           AGENT_NAME=claude-code TASK_IDENTIFIER=cart-jakarta-to-quarkus uv run evaluate.py

       Available agents include: claude-code, claude-code-skills, scarfbench-solution,
       aider, codex, opencode, goose, gemini-cli, etc.
       See `harbor run --help` for the full list.

       Claude-based agents (claude-code, claude-code-skills, scarfbench-solution)
       with Anthropic models route through the Model Proxy's Anthropic-protocol
       endpoint (ANTHROPIC_API_KEY/ANTHROPIC_BASE_URL).  With non-Anthropic
       models, they use both endpoints: ANTHROPIC_* for auth (Claude Code
       requires a valid ANTHROPIC_API_KEY to start) and OPENAI_* for the actual
       API calls (the model is not available on the Anthropic-protocol endpoint).

    2. AGENT_IMPORT_PATH - Use a custom Python agent class.  For advanced use cases
       where you need to control agent behavior programmatically.
       Example:
           AGENT_IMPORT_PATH="my_solution:MyAgent" TASK_IDENTIFIER=cart-jakarta-to-quarkus uv run evaluate.py

    The Kaggle Model Proxy routes all models (Anthropic, Google, OpenAI, etc.)
    through a single OpenAI-compatible endpoint.  Set ``LLM_DEFAULT`` to the
    full model name including provider prefix (e.g. ``anthropic/claude-haiku-4-5``,
    ``google/gemini-3-flash-preview``, ``openai/gpt-oss-120b``).  The correct
    API key and base URL env vars are set automatically based on the provider
    and agent type.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import kaggle_benchmarks as kbench

from harbor.models.trial.config import (
    AgentConfig,
    EnvironmentConfig,
    TaskConfig,
    TrialConfig,
    VerifierConfig,
)
from harbor.models.verifier.result import VerifierResult
from harbor.trial.trial import Trial

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DATASET_DIR = Path("/app/dataset/scarfbench")
TASK_IDENTIFIER = os.environ.get("TASK_IDENTIFIER", "")
AGENT_IMPORT_PATH = os.environ.get("AGENT_IMPORT_PATH", "")
AGENT_NAME = os.environ.get("AGENT_NAME", "")

# Kaggle Model Proxy env vars
MODEL_PROXY_URL = os.environ.get("MODEL_PROXY_URL", "")
MODEL_PROXY_API_KEY = os.environ.get("MODEL_PROXY_API_KEY", "")
LLM_DEFAULT = os.environ.get("LLM_DEFAULT", "google/gemini-3-flash-preview")
DEBUG = os.environ.get("DEBUG", "").lower() == "true"

# Model-Proxy interposer (proxy_shim.py).  When enabled, Claude Code and codex
# are routed through the shim running in the OUTER container instead of talking
# to the Model Proxy directly.  
#   - /anthropic: hoist an in-array role:system message to the top-level field
#     (fixes Claude Code's "400 failed to convert message").
#   - /openapi:  re-inject the provider prefix codex strips (fixes the 503 on a
#     bare model name).
# The agent runs in the INNER task container, so it reaches the outer-container
# shim via the docker bridge gateway, published to the task container as
# ``host.docker.internal`` by an extra compose override (see _shim_compose_override).
# Set USE_PROXY_SHIM=0 to disable once the proxy/harbor are fixed upstream.
USE_PROXY_SHIM = os.environ.get("USE_PROXY_SHIM", "1") != "0"
SHIM_PORT = os.environ.get("SHIM_PORT", "8787")
# The hostname the INNER task container uses to reach the outer container.
SHIM_HOST = os.environ.get("SHIM_HOST", "host.docker.internal")

# Cap the verifier timeout.  Scarfbench task.toml sets [verifier] timeout_sec
# to 1800s, but real verifications finish in ~75-230s.  A no-op or incomplete
# migration (e.g. an agent that quits without writing changes) makes the
# compile/deploy/health check hang for the full duration, wasting ~20 min per
# trial.  Cap it so those fail fast.  Set VERIFIER_TIMEOUT_SEC=0 to disable.
VERIFIER_TIMEOUT_SEC = float(os.environ.get("VERIFIER_TIMEOUT_SEC", "600"))

# Override the agent timeout.  Slow per-turn models (e.g. gemini-3-flash via
# the Model Proxy takes ~2 min/turn) can run out of time mid-migration even
# though they're making real progress.  Default 1800s gives a full migration
# room to finish.  Set AGENT_TIMEOUT_SEC=0 to fall back to the task default.
AGENT_TIMEOUT_SEC = float(os.environ.get("AGENT_TIMEOUT_SEC", "1800"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_task_path(task_identifier: str) -> Path:
    """Resolve the task directory from TASK_IDENTIFIER."""
    task_path = DATASET_DIR / task_identifier
    if not task_path.is_dir():
        available = sorted(p.name for p in DATASET_DIR.iterdir() if p.is_dir())
        msg = (
            f"Task directory not found: {task_path}\n"
            f"Available tasks: {available[:10]}... "
            f"({len(available)} total)"
        )
        raise FileNotFoundError(msg)
    return task_path


_CLAUDE_AGENTS = {
    "claude-code",
    "claude-code-skills",
    "scarfbench-solution",
}

_OPENCODE_AGENTS = {
    "opencode",
    "opencode-skills-v3",
    "opencode-scarfbench",
}

_CODEX_AGENTS = {
    "codex",
}


def _shim_applies(agent_name: str) -> bool:
    """Whether this agent should be routed through proxy_shim.

    - Claude Code: Anthropic in-array-system 400 + integer-schema 400 workarounds.
    - codex: bare-model 503 workaround.
    - opencode: gemini thought_signature capture/restore + de-stream (choices
      fix) + min-tokens floor on /chat/completions.  These make tool-using and
      thinking models work through the proxy that 0.15's base OpenCode no longer
      handles (it dropped the openai-compatible rewrite + streaming proxy).

    Everything else talks to the proxy directly.  Requires the proxy + shim on.
    """
    return (
        USE_PROXY_SHIM
        and bool(MODEL_PROXY_URL)
        and agent_name in (_CLAUDE_AGENTS | _CODEX_AGENTS | _OPENCODE_AGENTS)
    )


def _shim_base_url() -> str:
    """Base URL the inner task container uses to reach the outer-container shim."""
    return f"http://{SHIM_HOST}:{SHIM_PORT}"


def _write_shim_compose_override() -> Path:
    """Write a docker-compose override mapping SHIM_HOST -> host-gateway.

    The agent runs in the inner task container, whose ``127.0.0.1`` is not the
    outer container's.  ``host-gateway`` is docker's built-in alias for the
    bridge gateway, i.e. the outer container where the shim binds
    ``0.0.0.0:$SHIM_PORT``.  Adding it via ``extra_hosts`` on the ``main``
    service lets the agent resolve ``host.docker.internal`` to the shim without
    hard-coding the bridge IP.

    Harbor merges this file after the build/prebuilt compose (see
    ``DockerEnvironment._docker_compose_paths``); ``extra_hosts`` is additive,
    so it does not disturb task-authored networking.  Returns the file path to
    pass in ``EnvironmentConfig.extra_docker_compose``.
    """
    override = (
        "services:\n"
        "  main:\n"
        "    extra_hosts:\n"
        f'      - "{SHIM_HOST}:host-gateway"\n'
    )
    fd, path = tempfile.mkstemp(prefix="shim-hosts-", suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        f.write(override)
    return Path(path)


def _build_model_name(agent_name: str = "") -> str:
    """Build the model name in the format expected by the agent.

    ``LLM_DEFAULT`` includes the original provider prefix (e.g.
    ``anthropic/claude-haiku-4-5``, ``google/gemini-3-flash-preview``).
    The Kaggle Model Proxy requires the FULL ``provider/model`` name in the
    ``model`` field of every request — on both its endpoints:

    - ``/anthropic`` (Anthropic protocol) — verified: ``google/gemini-3-flash-preview``
      returns 200, a bare model id 503s.
    - ``/openapi`` (OpenAI protocol) — same: full name 200, bare name 503s.

    We transform ``LLM_DEFAULT`` per agent so the string the agent ultimately
    puts in the request body is the full ``provider/model``:

    - **Claude-based agents**: keep the full ``provider/model``.  Claude Code
      sends ``ANTHROPIC_MODEL`` verbatim when ``ANTHROPIC_BASE_URL`` is set
      (a custom base URL), so the proxy receives the full name.

    - **OpenCode-based agents**: rewrite to ``openai/<provider/model>``.
      opencode splits on the first ``/`` → provider ``openai`` (so it forwards
      ``OPENAI_API_KEY`` + ``OPENAI_BASE_URL`` and reads the base URL from its
      provider options) and model id ``<provider/model>`` — the full name the
      proxy needs in the request body.

    - **Codex agents**: keep the full ``provider/model``.  NOTE: codex strips
      the model to its bare name (``split("/")[-1]``) before sending, so the
      proxy will 503 for provider-prefixed models.  Codex therefore only works
      against the proxy for models whose bare id the proxy accepts; this can't
      be fixed from here (needs a harbor-side change).

    - **Other agents**: Pass ``LLM_DEFAULT`` through as-is.
    """
    # OpenCode-based agents with Model Proxy: use the openai/ provider prefix
    # with the FULL provider/model name as the model id.  opencode splits on
    # the first "/", registers provider "openai" (forwarding OPENAI_* creds and
    # the OPENAI_BASE_URL into its provider options), and sends the remaining
    # "provider/model" as the model id — which is what the proxy requires.
    if agent_name in _OPENCODE_AGENTS and MODEL_PROXY_URL:
        return f"openai/{LLM_DEFAULT}"

    # Claude- and codex-based agents (and everything else) keep the full
    # provider/model name.  The proxy needs it verbatim on both endpoints.
    return LLM_DEFAULT


def _build_agent_env(agent_name: str = "") -> dict[str, str]:
    """Build environment variables to pass to the agent.

    The Kaggle Model Proxy exposes the same set of models on two
    protocol endpoints, both of which want the FULL ``provider/model`` name
    in the request body:

    - ``{MODEL_PROXY_URL}/anthropic`` — Anthropic protocol (x-api-key,
      /v1/messages).  Used by Claude Code (``ANTHROPIC_API_KEY`` +
      ``ANTHROPIC_BASE_URL``).
    - ``{MODEL_PROXY_URL}/openapi`` — OpenAI protocol (Bearer auth,
      /chat/completions).  Used by codex and opencode (``OPENAI_API_KEY`` +
      ``OPENAI_BASE_URL``).

    We derive BOTH credential families from the single Model Proxy key/URL so
    that whichever agent runs (claude-code, codex, opencode, …) finds the
    variable names it expects.  This mirrors the ``.env`` proxy credentials
    onto the standard ``ANTHROPIC_*`` / ``OPENAI_*`` names.

    Because several harbor-new agents read the orchestrator's ``os.environ``
    directly rather than only ``AgentConfig.env`` (e.g. opencode reads keys
    from ``os.environ``; claude_code reads ``ANTHROPIC_BASE_URL`` from
    ``os.environ``), we ALSO write the derived values back into ``os.environ``
    — not just the returned dict.

    Direct API key / base URL env vars already present in the environment take
    priority over the Model Proxy, allowing local testing with your own key.
    """
    env: dict[str, str] = {}
    provider = LLM_DEFAULT.split("/", 1)[0] if "/" in LLM_DEFAULT else ""

    # Model Proxy base URLs (if the proxy is configured).  When the interposer
    # is active for this agent, point its base URLs at the shim (running in the
    # outer container, reached via SHIM_HOST) instead of the proxy directly.
    # The shim forwards to {MODEL_PROXY_URL}{path} after applying its per-path
    # transform; both transforms are no-op-safe, so routing both protocol
    # families through it is harmless even for agents that use only one.
    if _shim_applies(agent_name):
        proxy_base = _shim_base_url()
        print(
            f"[evaluate] Routing {agent_name} through proxy_shim at {proxy_base}",
            flush=True,
        )
    else:
        proxy_base = MODEL_PROXY_URL
    proxy_openai_url = f"{proxy_base}/openapi" if MODEL_PROXY_URL else ""
    proxy_anthropic_url = f"{proxy_base}/anthropic" if MODEL_PROXY_URL else ""

    # Direct env vars (set by the user for local testing) take priority.
    direct_openai_key = os.environ.get("OPENAI_API_KEY")
    direct_openai_url = os.environ.get("OPENAI_BASE_URL")
    direct_anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    direct_anthropic_url = os.environ.get("ANTHROPIC_BASE_URL")
    direct_gemini_key = os.environ.get("GEMINI_API_KEY")

    # --- Anthropic-protocol credentials (Claude Code) ---
    anthropic_key = direct_anthropic_key or MODEL_PROXY_API_KEY
    anthropic_url = direct_anthropic_url or proxy_anthropic_url
    if anthropic_key:
        env["ANTHROPIC_API_KEY"] = anthropic_key
    if anthropic_url:
        env["ANTHROPIC_BASE_URL"] = anthropic_url

    # --- OpenAI-protocol credentials (codex, opencode) ---
    openai_key = direct_openai_key or MODEL_PROXY_API_KEY
    openai_url = direct_openai_url or proxy_openai_url
    if openai_key:
        env["OPENAI_API_KEY"] = openai_key
    if openai_url:
        env["OPENAI_BASE_URL"] = openai_url

    # Provider-specific native key: only when a direct key is available.
    # Do NOT set this to the proxy key — native SDKs (e.g. gemini-cli) connect
    # directly to the provider and cannot route through the proxy.
    if provider == "google" and direct_gemini_key:
        env["GEMINI_API_KEY"] = direct_gemini_key

    # Pass through the raw Kaggle env vars for custom agents that want them.
    if MODEL_PROXY_URL:
        env["MODEL_PROXY_URL"] = MODEL_PROXY_URL
    if MODEL_PROXY_API_KEY:
        env["MODEL_PROXY_API_KEY"] = MODEL_PROXY_API_KEY
    if LLM_DEFAULT:
        env["LLM_DEFAULT"] = LLM_DEFAULT

    # Mirror the derived credentials into os.environ so agents that read the
    # orchestrator's process environment directly (opencode's key forwarding,
    # claude_code's ANTHROPIC_BASE_URL lookup) pick them up.  AgentConfig.env
    # alone is not enough for those code paths.
    os.environ.update(env)

    return env


# Mapping from framework names used in task identifiers to the canonical
# names expected by scarfbench agents.
_FRAMEWORK_ALIASES: dict[str, str] = {
    "jakarta": "Jakarta EE",
    "quarkus": "Quarkus",
    "spring": "Spring",
}


def _parse_frameworks_from_task(task_identifier: str) -> dict[str, str]:
    """Extract framework_from and framework_to from the task identifier.

    Task identifiers follow the pattern ``<name>-<from>-to-<to>`` (e.g.
    ``cargotracker-spring-to-quarkus``).  Returns a dict with
    ``framework_from`` and ``framework_to`` keys suitable for passing
    as agent kwargs.
    """
    # Match the "-X-to-Y" suffix (e.g. "-spring-to-quarkus").
    # The framework name is the last component before and after "-to-".
    parts = task_identifier.lower().split("-")
    kwargs: dict[str, str] = {}

    # Find the "-to-" boundary
    for i in range(len(parts) - 2):
        if parts[i + 1] == "to":
            from_key = parts[i]
            to_key = parts[i + 2]
            from_name = _FRAMEWORK_ALIASES.get(from_key)
            to_name = _FRAMEWORK_ALIASES.get(to_key)
            if from_name and to_name:
                kwargs["framework_from"] = from_name
                kwargs["framework_to"] = to_name
            break

    return kwargs


def _print_model_proxy_log() -> None:
    """Fetch and print the latest request log from the Kaggle Model Proxy."""
    if not MODEL_PROXY_URL:
        return
    try:
        import requests

        log_url = f"{MODEL_PROXY_URL}/logs/latest"
        log_resp = requests.get(
            log_url,
            headers={"Authorization": f"Bearer {MODEL_PROXY_API_KEY}"},
            timeout=10,
        )
        print(
            f"[evaluate] Model Proxy log status: {log_resp.status_code}",
            flush=True,
        )
        if log_resp.status_code == 200:
            print(f"[evaluate] Model Proxy log: {log_resp.text}", flush=True)
    except Exception as exc:
        print(f"[evaluate] Model Proxy log error: {exc}", flush=True)


def _rewards_to_score(rewards: dict[str, float | int] | None) -> float:
    """Convert verifier rewards dict to a single 0-1 score.

    The scarfbench verifier emits three equally-weighted signals:
    ``compile``, ``deploy``, and ``health`` (each 0 or 1).  The score is their
    mean, so a fully clean run (all three = 1) scores 1.0.
    """
    if rewards is None:
        return 0.0

    compile_score = float(rewards.get("compile", 0))
    deploy_score = float(rewards.get("deploy", 0))
    health_score = float(rewards.get("health", 0))

    return (compile_score + deploy_score + health_score) / 3.0


# ---------------------------------------------------------------------------
# Core evaluation
# ---------------------------------------------------------------------------


async def _run_trial(
    task_identifier: str,
) -> tuple[VerifierResult | None, dict[str, float | int] | None, float]:
    """Run a single Harbor trial for the given scarfbench task.

    Returns:
        Tuple of (verifier_result, rewards_dict, score).
    """
    task_path = _resolve_task_path(task_identifier)

    # Build configs
    task_config = TaskConfig(path=task_path)

    # Determine the effective agent name (for model name formatting).
    effective_agent = AGENT_NAME or "opencode-skills-v3"
    model_name = _build_model_name(agent_name=effective_agent)

    # Warn about agent/model/proxy incompatibilities.
    if MODEL_PROXY_URL:
        if effective_agent == "gemini-cli" and not os.environ.get("GEMINI_API_KEY"):
            print(
                "WARNING: gemini-cli uses the Google SDK which cannot route through "
                "the Model Proxy.  Either provide a direct GEMINI_API_KEY or use an "
                "OpenCode-based agent (e.g. opencode-skills-v3) with a google/* model.",
                file=sys.stderr,
            )
        # codex strips the model to its bare name before sending, but the proxy
        # requires the full provider/model — so provider-prefixed models 503.
        # The interposer re-injects the prefix, so only warn when it's inactive.
        if (
            effective_agent in _CODEX_AGENTS
            and "/" in LLM_DEFAULT
            and not _shim_applies(effective_agent)
        ):
            print(
                f"WARNING: codex sends only the bare model id (stripping the "
                f"'{LLM_DEFAULT.split('/', 1)[0]}/' prefix), but the Model Proxy "
                "requires the full provider/model name.  This model will likely 503 "
                "with codex; use claude-code or an OpenCode-based agent instead.",
                file=sys.stderr,
            )

    # Parse framework migration info from the task identifier for agents
    # that need it (scarfbench-solution, opencode-skills-v3, etc.).
    framework_kwargs = _parse_frameworks_from_task(task_identifier)

    # Build agent env vars (agent-aware: Claude agents need ANTHROPIC_* env vars
    # regardless of model provider prefix when using the Model Proxy).
    agent_env = _build_agent_env(agent_name=effective_agent)

    # Select agent: AGENT_IMPORT_PATH > AGENT_NAME > default (opencode-skills-v3)
    if AGENT_IMPORT_PATH:
        agent_config = AgentConfig(
            import_path=AGENT_IMPORT_PATH,
            model_name=model_name,
            env=agent_env,
            kwargs=framework_kwargs,
        )
    elif AGENT_NAME:
        agent_config = AgentConfig(
            name=AGENT_NAME,
            model_name=model_name,
            env=agent_env,
            kwargs=framework_kwargs,
        )
    else:
        agent_config = AgentConfig(
            name="opencode-skills-v3",
            model_name=model_name,
            env=agent_env,
            kwargs=framework_kwargs,
        )

    # When routing an agent through the shim, publish the outer-container shim
    # to the inner task container as SHIM_HOST via a compose override.
    extra_compose: list[Path] = []
    if _shim_applies(effective_agent) and SHIM_HOST == "host.docker.internal":
        override_path = _write_shim_compose_override()
        extra_compose.append(override_path)
        print(
            f"[evaluate] Added compose override for {SHIM_HOST}->host-gateway: "
            f"{override_path}",
            flush=True,
        )

    environment_config = EnvironmentConfig(
        type="docker",
        delete=True,
        extra_docker_compose=extra_compose,
    )

    verifier_config = VerifierConfig(
        override_timeout_sec=VERIFIER_TIMEOUT_SEC or None,
    )

    trial_config = TrialConfig(
        task=task_config,
        agent=agent_config,
        environment=environment_config,
        verifier=verifier_config,
    )

    # Debug: print the effective agent env vars and test Model Proxy connectivity.
    # Use sys.stdout.flush() after each print — Python buffers stdout when
    # not connected to a tty (e.g. inside Docker), so prints may never appear.
    if MODEL_PROXY_URL:
        print(f"[evaluate] Agent: {effective_agent}, Model: {model_name}", flush=True)
        for k, v in sorted(agent_env.items()):
            # Mask API keys for security.
            if "KEY" in k or "TOKEN" in k:
                display = v[:8] + "..." if len(v) > 8 else v
            else:
                display = v
            print(f"[evaluate]   {k}={display}", flush=True)

        # Test Model Proxy connectivity with a simple chat completion.
        try:
            import requests

            openai_url = f"{MODEL_PROXY_URL}/openapi"
            print(f"[evaluate] Testing Model Proxy at: {openai_url}", flush=True)
            resp = requests.post(
                f"{openai_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {MODEL_PROXY_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": LLM_DEFAULT,
                    "messages": [{"role": "user", "content": "Say hello in one word."}],
                    "max_tokens": 16,
                },
                timeout=30,
            )
            print(
                f"[evaluate] Model Proxy test response: {resp.status_code}",
                flush=True,
            )
            if resp.status_code == 200:
                body = resp.json()
                content = (
                    body.get("choices", [{}])[0].get("message", {}).get("content", "")
                )
                print(
                    f"[evaluate] Model Proxy test OK: {content.strip()[:100]}",
                    flush=True,
                )
            else:
                print(
                    f"[evaluate] Model Proxy test FAILED: {resp.text[:500]}", flush=True
                )
        except Exception as exc:
            print(f"[evaluate] Model Proxy test error: {exc}", flush=True)

    if DEBUG:
        print("Pre trial model proxy logs")
        _print_model_proxy_log()

    # Create and run the trial
    trial = await Trial.create(trial_config)
    result = await trial.run()

    if DEBUG:
        print("Post trial model proxy logs")
        _print_model_proxy_log()

    rewards = result.verifier_result.rewards if result.verifier_result else None
    score = _rewards_to_score(rewards)

    return result.verifier_result, rewards, score


# ---------------------------------------------------------------------------
# kaggle-benchmarks integration
# ---------------------------------------------------------------------------


@kbench.task(name="scarfbench")
def scarfbench_task() -> dict:
    """Run the scarfbench evaluation for the requested task.

    Returns a dict with reward details for the kaggle-benchmarks SDK
    to serialize into *.task.json and *.run.json.
    """
    if not TASK_IDENTIFIER:
        msg = "TASK_IDENTIFIER environment variable is required"
        raise ValueError(msg)

    # Ensure output files are saved to the mounted directory when running via Docker.
    os.chdir("/kaggle/working")

    verifier_result, rewards, score = asyncio.run(_run_trial(TASK_IDENTIFIER))

    return {
        "task_identifier": TASK_IDENTIFIER,
        "score": score,
        "rewards": rewards,
        "passed": score > 0.5,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if not TASK_IDENTIFIER:
        print(
            "ERROR: TASK_IDENTIFIER environment variable is required.\n"
            "Example: TASK_IDENTIFIER=cart-jakarta-to-quarkus",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"[evaluate] Running scarfbench task: {TASK_IDENTIFIER}", flush=True)

    try:
        # Both store_task (*.task.json) and Task.run() (*.run.json) write to the
        # CURRENT working directory.  chdir into the mounted output dir here,
        # BEFORE store_task — otherwise the task file lands in /app (the Docker
        # WORKDIR, unmounted) and is lost on teardown, while only the run file,
        # written after scarfbench_task's own chdir, survives.
        if os.path.isdir("/kaggle/working"):
            os.chdir("/kaggle/working")

        # The kaggle-benchmarks SDK's Task.run() only writes the .run.json
        # file.  We must explicitly store the task definition to produce the
        # required .task.json file as well.
        kbench.client.store_task(scarfbench_task)
        scarfbench_task.run()
    except Exception:
        print("[evaluate] Task failed with exception:", file=sys.stderr)
        raise

    print("[evaluate] Done. Check /kaggle/working for output files.", flush=True)
