# scarfbench (Kaggle Model Proxy)

Runs a coding agent against a benchmark task inside Docker, routing the agent's
model calls through the **Kaggle Model Proxy** (`MODEL_PROXY_URL`). A small
interposer, [`proxy_shim.py`](proxy_shim.py), sits between the agent and the
proxy to paper over a handful of proxy/agent incompatibilities (see below).

## Quick start

```bash
# creds live in .env: MODEL_PROXY_URL, MODEL_PROXY_API_KEY, LLMS_AVAILABLE
./run.sh [TASK_IDENTIFIER] [MODEL] [AGENT_NAME]

# examples
./run.sh cart-jakarta-to-quarkus zai/glm-5 opencode-skills-v3
./run.sh cart-jakarta-to-quarkus anthropic/claude-haiku-4-5@20251001 claude-code
```

Defaults: task `cart-jakarta-to-quarkus`, agent `opencode-skills-v3`. Always
pass the **full `provider/model`** id — bare ids are rejected by the proxy (503).

## Which models work with which agents

Two things decide compatibility: the **protocol** the agent speaks (does the
proxy serve it?) and whether the model is **"clean"** or a **"signature"** model.

- **Clean models** (`zai/glm-5`, `openai/gpt-oss-120b`, and likely
  `deepseek-ai/deepseek-v3.2`, `qwen/qwen3-next-80b-a3b-instruct`) return normal
  tool calls and drive a multi-turn loop with **no shim help**.
- **Signature models** (`google/gemini-3-flash-preview`,
  `google/gemini-3.1-flash-lite-preview`) require an opaque `thought_signature`
  echoed back every turn; the proxy mishandles it, so they **need the shim**.

| Agent | Protocol | Clean models (glm-5, gpt-oss) | Signature models (gemini) |
|---|---|---|---|
| **claude-code** | Anthropic `/anthropic` | ✅ native `tool_use` (shim fixes 2 request-side 400s) | ⚙ needs `ANTHROPIC_TRANSLATE=1` (proxy never surfaces gemini `tool_use` on `/anthropic`) |
| **opencode** / **opencode-skills-v3** | OpenAI `/openapi/chat/completions` | ✅ works | ⚙ shim restores dropped signature + de-streams |
| **codex** | OpenAI `/openapi/responses` | ⚙ shim re-injects the provider prefix (codex sends a bare id → 503) | ⚙ prefix + signature; also hits proxy bug #4, effectively blocked |
| **gemini-cli** / **antigravity-cli** | Google native | ○ can't reach the Kaggle proxy at all — no Google door, no base-URL forwarding | ○ same |

`anthropic/claude-haiku-4-5@20251001` on **claude-code** is the cleanest native
fit (native Anthropic `tool_use`, no converter gap). This is the **canonical
setup** and needs no extra env vars.

Fuller details: [`knowledge/MODEL_AGENT_MATRIX.md`](knowledge/MODEL_AGENT_MATRIX.md),
[`knowledge/HARBOR_AGENT_ENV_MATRIX.md`](knowledge/HARBOR_AGENT_ENV_MATRIX.md),
[`knowledge/RAW_MODEL_FORMATS.md`](knowledge/RAW_MODEL_FORMATS.md).

## Adding your own agent

Three ways to pick an agent, in precedence order:

1. **Built-in harbor agent** — set `AGENT_NAME` (or pass as the 3rd `run.sh`
   arg). No code needed: `AGENT_NAME=aider`, `AGENT_NAME=claude-code`, etc.
   An agent can reach the proxy only if it **forwards a base-URL override** for a
   protocol the proxy serves (`/openapi` or `/anthropic`). See
   `knowledge/HARBOR_AGENT_ENV_MATRIX.md` for which of the ~30 harbor agents
   qualify.

2. **Custom Python agent** — set `AGENT_IMPORT_PATH="my_module:MyAgent"`. The
   class must subclass a harbor agent. This is how the vendored
   [`skills_agent/`](skills_agent/) agent (`opencode-skills-v3`, dropped from
   harbor 0.15.0) is re-shipped.

3. **Default** — if neither is set, `opencode-skills-v3` runs.

**Does your new agent need the shim?** Only if it's in one of the routed sets in
[`evaluate.py`](evaluate.py) (`_CLAUDE_AGENTS`, `_OPENCODE_AGENTS`,
`_CODEX_AGENTS`). Add your agent name to the matching set if it hits the same
proxy quirks; otherwise it talks to the proxy directly. The shim's fixes:

- **`/anthropic` (claude-code):** hoist in-array `system` → top-level `system`,
  strip proxy-breaking schema keywords (`maxLength`/`minLength`/`min|maxItems`).
  With `ANTHROPIC_TRANSLATE=1`, also translate the whole exchange to `/openapi`
  and rebuild the Anthropic response (only needed for gemini-on-claude-code).
- **`/openapi` (codex, opencode):** re-inject the provider prefix codex strips,
  capture/restore the gemini `thought_signature`, floor `max_tokens` for
  thinking models, and de-stream so `choices`-bearing SSE reaches opencode.

Turn the shim off entirely with `USE_PROXY_SHIM=0`.
