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


def _build_model_name(agent_name: str = "") -> str:
    """Build the model name in the format expected by the agent.

    ``LLM_DEFAULT`` includes the original provider prefix (e.g.
    ``anthropic/claude-haiku-4-5``, ``google/gemini-3-flash-preview``).
    We transform it based on the agent type:

    - **Claude-based agents with Anthropic models**: Strip the
      ``anthropic/`` provider prefix.  The Anthropic endpoint expects
      a standard model ID like ``claude-haiku-4-5@20251001``.

    - **Claude-based agents with non-Anthropic models**: Keep the full
      ``provider/model`` name.  These route through the OpenAI endpoint
      which requires the full format.

    - **OpenCode-based agents**: Rewrite to ``openai-compatible/<provider/model>``
      when using the Model Proxy.  The Kaggle Model Proxy requires the full
      ``provider/model`` format (e.g. ``zai/glm-5``) in the ``model`` field
      of API requests.  By passing ``openai-compatible/zai/glm-5``, opencode
      splits on the first ``/`` and registers ``zai/glm-5`` as the model ID
      in its config — so that's what gets sent in the API request body.

    - **Other agents**: Pass ``LLM_DEFAULT`` through as-is.
    """
    provider = LLM_DEFAULT.split("/", 1)[0] if "/" in LLM_DEFAULT else ""

    # Claude-based agents with Anthropic models: strip provider prefix.
    # The Anthropic endpoint expects standard Anthropic model IDs.
    if agent_name in _CLAUDE_AGENTS and provider == "anthropic":
        if "/" in LLM_DEFAULT:
            return LLM_DEFAULT.split("/", 1)[-1]
        return LLM_DEFAULT

    # Claude-based agents with non-Anthropic models via Model Proxy: keep
    # the full provider/model name.  They go through the OpenAI endpoint
    # which requires the full format (same as opencode agents).
    if agent_name in _CLAUDE_AGENTS and MODEL_PROXY_URL:
        return LLM_DEFAULT

    # OpenCode-based agents with Model Proxy: use openai-compatible/ prefix
    # with the FULL provider/model name.  The Kaggle Model Proxy requires
    # "provider/model" (e.g. "zai/glm-5") — if we strip the provider prefix,
    # the proxy returns 503 "Service Unavailable".  By keeping the full name
    # as the model_id, opencode sends it as-is in the API request body.
    if agent_name in _OPENCODE_AGENTS and MODEL_PROXY_URL:
        return f"openai-compatible/{LLM_DEFAULT}"

    return LLM_DEFAULT


def _build_agent_env(agent_name: str = "") -> dict[str, str]:
    """Build environment variables to pass to the agent.

    The Kaggle Model Proxy has two endpoints:

    - ``/models/anthropic/`` — Anthropic-protocol endpoint (x-api-key
      header, /v1/messages).  Only supports Anthropic models.
    - ``/models/openapi/`` — OpenAI-protocol endpoint (Bearer auth,
      /chat/completions).  Supports all models (Anthropic, Google,
      DeepSeek, etc.) via OpenAI-compatible routing.

    **Claude-based agents** (claude-code, claude-code-skills,
    scarfbench-solution) with Anthropic models use ``ANTHROPIC_API_KEY`` +
    ``ANTHROPIC_BASE_URL`` pointing to the Anthropic endpoint.  With
    non-Anthropic models, they use ``OPENAI_API_KEY`` + ``OPENAI_BASE_URL``
    pointing to the OpenAI endpoint — Claude Code supports both protocols.

    **All other agents** use ``OPENAI_API_KEY`` + ``OPENAI_BASE_URL``
    pointing to the OpenAI endpoint, regardless of the model's provider
    prefix.  The proxy routes to the correct upstream based on the model
    name (e.g. ``anthropic/claude-haiku-4-5``, ``google/gemini-3-flash-preview``,
    ``zai/glm-5`` all work through the OpenAI endpoint).

    Direct API key / base URL env vars take priority over Model Proxy
    credentials, allowing local testing with your own key.
    """
    env: dict[str, str] = {}
    provider = LLM_DEFAULT.split("/", 1)[0] if "/" in LLM_DEFAULT else ""

    # Determine the Model Proxy base URLs (if available).
    proxy_openai_url = f"{MODEL_PROXY_URL}/openapi" if MODEL_PROXY_URL else ""
    proxy_anthropic_url = f"{MODEL_PROXY_URL}/anthropic" if MODEL_PROXY_URL else ""

    # Direct env vars take priority over Model Proxy.
    direct_api_key = os.environ.get("OPENAI_API_KEY")
    direct_base_url = os.environ.get("OPENAI_BASE_URL")
    direct_anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    direct_anthropic_url = os.environ.get("ANTHROPIC_BASE_URL")
    direct_gemini_key = os.environ.get("GEMINI_API_KEY")

    if agent_name in _CLAUDE_AGENTS:
        if provider == "anthropic":
            # Claude agents with Anthropic models use the Anthropic-protocol
            # endpoint for native protocol support.
            if direct_anthropic_key:
                env["ANTHROPIC_API_KEY"] = direct_anthropic_key
            elif MODEL_PROXY_API_KEY:
                env["ANTHROPIC_API_KEY"] = MODEL_PROXY_API_KEY

            if direct_anthropic_url:
                env["ANTHROPIC_BASE_URL"] = direct_anthropic_url
            elif proxy_anthropic_url:
                env["ANTHROPIC_BASE_URL"] = proxy_anthropic_url
        else:
            # Claude agents with non-Anthropic models via the Kaggle Model
            # Proxy.  claude_code.py starts a local Model Gateway that speaks
            # both Anthropic and OpenAI protocols and routes through
            # kaggle_benchmarks.llm.  We just need to pass the proxy env vars
            # so claude_code.py can detect the Kaggle environment and start
            # the gateway.  The gateway handles protocol translation internally.
            #
            # Do NOT set OPENAI_BASE_URL or ANTHROPIC_BASE_URL here —
            # claude_code.py overrides them to point to localhost (the gateway),
            # but _extra_env wins the merge, so setting them here would
            # override the gateway URL back to the proxy.
            if MODEL_PROXY_API_KEY:
                env["ANTHROPIC_API_KEY"] = MODEL_PROXY_API_KEY
            elif direct_anthropic_key:
                env["ANTHROPIC_API_KEY"] = direct_anthropic_key
                if direct_anthropic_url:
                    env["ANTHROPIC_BASE_URL"] = direct_anthropic_url
    else:
        # All other agents use the OpenAI-protocol endpoint.
        # The proxy routes to the correct upstream based on the model name,
        # so any provider prefix works (anthropic/*, google/*, openai/*, etc.).
        if direct_api_key:
            env["OPENAI_API_KEY"] = direct_api_key
        elif MODEL_PROXY_API_KEY:
            env["OPENAI_API_KEY"] = MODEL_PROXY_API_KEY

        if direct_base_url:
            env["OPENAI_BASE_URL"] = direct_base_url
        elif proxy_openai_url:
            env["OPENAI_BASE_URL"] = proxy_openai_url

        # Set provider-specific keys only when there's a direct key available.
        # Do NOT set provider keys to the proxy key — agents like gemini-cli
        # use native SDKs that connect directly to the provider's API and
        # cannot route through the proxy's OpenAI-compatible endpoint.
        if provider == "google" and direct_gemini_key:
            env["GEMINI_API_KEY"] = direct_gemini_key

    # Also pass through the raw Kaggle env vars in case a custom agent
    # needs them.
    if MODEL_PROXY_URL:
        env["MODEL_PROXY_URL"] = MODEL_PROXY_URL
    if MODEL_PROXY_API_KEY:
        env["MODEL_PROXY_API_KEY"] = MODEL_PROXY_API_KEY
    if LLM_DEFAULT:
        env["LLM_DEFAULT"] = LLM_DEFAULT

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

    Scarfbench rewards have keys: compile, deploy, tests_passed, tests_total.
    We compute: (compile * 0.3 + deploy * 0.3 + test_fraction * 0.4)
    where test_fraction = tests_passed / max(tests_total, 1).
    """
    if rewards is None:
        return 0.0

    compile_score = float(rewards.get("compile", 0))
    deploy_score = float(rewards.get("deploy", 0))
    tests_passed = float(rewards.get("tests_passed", 0))
    tests_total = float(rewards.get("tests_total", 0))

    test_fraction = tests_passed / max(tests_total, 1)

    return compile_score * 0.3 + deploy_score * 0.3 + test_fraction * 0.4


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
    # The Model Proxy's OpenAI-compatible endpoint (/models/openapi/) supports
    # ALL models but only speaks the OpenAI protocol.  Agents that use other
    # protocols (Claude Code = Anthropic, Gemini CLI = Google) cannot use the
    # OpenAI endpoint and must go through their native-protocol endpoints
    # (/models/anthropic/, etc.) which may have limited model availability.
    if MODEL_PROXY_URL and not os.environ.get("ANTHROPIC_API_KEY"):
        if effective_agent == "gemini-cli":
            print(
                "WARNING: gemini-cli uses the Google SDK which cannot route through "
                "the Model Proxy's OpenAI-compatible endpoint.  Either provide a direct "
                "GEMINI_API_KEY or use an OpenCode-based agent (e.g. opencode-skills-v3) "
                "with a google/* model.",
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

    environment_config = EnvironmentConfig(
        type="docker",
        delete=True,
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
        # The kaggle-benchmarks SDK's Task.run() only writes the .run.json
        # file.  We must explicitly store the task definition to produce the
        # required .task.json file as well.
        kbench.client.store_task(scarfbench_task)
        scarfbench_task.run()
    except Exception:
        print("[evaluate] Task failed with exception:", file=sys.stderr)
        raise

    print("[evaluate] Done. Check /kaggle/working for output files.", flush=True)
