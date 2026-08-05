#!/usr/bin/env python3
"""Unified Model-Proxy interposer for Claude Code + codex.

A tiny stdlib HTTP forwarder that sits between an agent and the Kaggle Model
Proxy, applying one of two path-scoped body rewrites and forwarding everything
else verbatim.  See INTERPOSER_PLAN.md and PROXY_BUG_REPORT.md for the why.

Routing by request path:

    /anthropic/*  (Anthropic protocol, used by Claude Code)
        Hoist any ``{"role": "system", ...}`` entries out of the ``messages``
        array into the top-level ``system`` field.  Works around the proxy's
        Anthropic->OpenAI converter, which 400s ("failed to convert message")
        on an in-array system role.  cache_control on hoisted blocks is
        preserved so prompt caching survives.

    /openapi/*    (OpenAI protocol, used by codex / opencode)
        If the body ``model`` is a bare id (no ``/``), rewrite it to the full
        ``provider/model`` given by SHIM_FULL_MODEL.  Works around codex hard-
        coding ``--model <bare>`` while the proxy resolves the model only from
        the body and rejects the bare name.  Guard: a model that already
        contains ``/`` is left untouched (opencode safety — no double prefix).

    anything else
        Forwarded byte-for-byte.

Responses (including ``text/event-stream``) are streamed back verbatim without
buffering.

Config (all via env):
    MODEL_PROXY_URL      base URL of the real proxy (no trailing slash needed)
    MODEL_PROXY_API_KEY  proxy credential (x-api-key for /anthropic,
                         Authorization: Bearer for /openapi)
    SHIM_PORT            port to bind on 0.0.0.0 (default 8787)
    SHIM_FULL_MODEL      full provider/model to inject for bare /openapi models
                         (usually LLM_DEFAULT)
"""

import json
import os
import ssl
import sys
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MODEL_PROXY_URL = os.environ.get("MODEL_PROXY_URL", "").rstrip("/")
MODEL_PROXY_API_KEY = os.environ.get("MODEL_PROXY_API_KEY", "")
SHIM_PORT = int(os.environ.get("SHIM_PORT", "8787"))
SHIM_FULL_MODEL = os.environ.get("SHIM_FULL_MODEL", "")

# Translate Claude Code's /anthropic/v1/messages requests to the OpenAI protocol
# (/openapi/chat/completions) and translate the response back to Anthropic form.
# OFF by default: the canonical claude-code setup runs a NATIVE Anthropic model
# (anthropic/claude-haiku), whose `tool_use` surfaces correctly on the proxy's
# own /anthropic path — so the request-only fixes (system-hoist + schema-strip)
# are all it needs.  Set ANTHROPIC_TRANSLATE=1 ONLY to drive claude-code with a
# gemini model: the proxy's Anthropic->OpenAI RESPONSE converter never surfaces
# gemini's tool call as a `tool_use` block (verified live: only a `thinking`
# block, stop_reason end_turn, even with tool_choice forcing a tool), so
# claude-code can't tool-loop with gemini through /anthropic.  The /openapi path
# DOES return gemini tool calls (proven with a 5-turn loop), so translate ON
# routes claude-code through it and rebuilds the Anthropic response the `claude`
# CLI expects.
ANTHROPIC_TRANSLATE = os.environ.get("ANTHROPIC_TRANSLATE", "0") == "1"

# Minimum output-token budget enforced on /openapi/chat/completions requests.
# Thinking models (e.g. gemini-3-flash) spend output tokens on hidden reasoning
# before emitting content; a small/unset max_tokens lets them exhaust the budget
# on reasoning alone and return an empty completion.  Floor any lower/unset value
# so they have room to reason AND answer.  Lower it (or trim context) if the
# proxy 403s with "max estimated cost exceeds quota".  Port of streaming_proxy.mjs.
MIN_MAX_TOKENS = int(os.environ.get("MIN_MAX_TOKENS", "32768"))

# Per-request access logging.  ON by default: with --format=json the agent
# buffers all output until the run ends, and the proxy can silently 429/backoff
# ("experiencing heavy load") for minutes, which looks identical to a hang.
# Logging method/path/upstream-status/latency makes a rate-limited or erroring
# run obvious in the shim log.  On non-2xx we also log a short body snippet so
# the reason (rate_limit_error, quota, convert failure) is visible.  Set
# SHIM_ACCESS_LOG=0 to silence.
SHIM_ACCESS_LOG = os.environ.get("SHIM_ACCESS_LOG", "1") != "0"
_ERR_SNIPPET_LEN = 300

# Hop-by-hop headers must not be forwarded (RFC 7230 §6.1).  We also drop
# Host/Content-Length so urllib recomputes them for the upstream request, and
# the client's own credential headers so we can substitute the proxy key.
_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
_DROP_REQUEST_HEADERS = _HOP_BY_HOP | {
    "host",
    "content-length",
    "accept-encoding",  # avoid gzip so we relay a plain body; we don't decode
    "authorization",
    "x-api-key",
}
_DROP_RESPONSE_HEADERS = _HOP_BY_HOP | {"content-length", "content-encoding"}


def _log(msg: str) -> None:
    print(f"[proxy_shim] {msg}", file=sys.stderr, flush=True)


def _access_log(
    method: str,
    path: str,
    status: int,
    started: float,
    err_body: bytes | None = None,
) -> None:
    """Log one forwarded request: method, path, upstream status, latency.

    On a non-2xx status include a short snippet of the upstream body so the
    reason (e.g. ``rate_limit_error``, quota, convert failure) is visible
    without turning on full DEBUG.  No-op when SHIM_ACCESS_LOG=0.
    """
    if not SHIM_ACCESS_LOG:
        return
    ms = (time.monotonic() - started) * 1000.0
    # Drop the query string (may carry keys) and keep the routing path.
    clean_path = path.split("?", 1)[0]
    line = f"{method} {clean_path} -> {status} ({ms:.0f}ms)"
    if err_body and not (200 <= status < 300):
        snippet = err_body[:_ERR_SNIPPET_LEN].decode("utf-8", "replace")
        snippet = " ".join(snippet.split())  # collapse whitespace/newlines
        line += f" body={snippet}"
    _log(line)


def _build_ssl_context() -> ssl.SSLContext:
    """TLS context for the upstream connection.

    Prefer certifi's CA bundle (bundled via litellm/requests, and independent
    of the interpreter's OpenSSL default paths, which are unset on some Python
    builds — e.g. python.org macOS).  Fall back to the system defaults if
    certifi is unavailable (the Ubuntu container has ca-certificates).
    """
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 — any failure -> system defaults
        return ssl.create_default_context()


_SSL_CONTEXT = _build_ssl_context()

# JSON-Schema keywords the proxy's Anthropic->OpenAI tool-schema converter
# mangles: it emits the integer value as a string, then its own metaschema
# validator rejects it (`'40' is not of type 'integer'`), 400ing the whole
# request.  Verified 2026-07-07 against mp-staging, per-keyword:
#   maxLength, minLength, minItems, maxItems  -> 400 (mangled)
#   minimum, maximum, pattern                 -> 200 (fine, left alone)
# These four are validation-only constraints; stripping them from the tool
# schema is semantically harmless (the model still sees the field + its type),
# and it lets tools like Claude Code's ReportFindings (category maxLength=40)
# get past the converter.  See PROXY_BUG_REPORT.md.
_BROKEN_SCHEMA_KEYWORDS = ("maxLength", "minLength", "minItems", "maxItems")


def _strip_broken_schema_keywords(node: object) -> object:
    """Recursively remove proxy-breaking schema keywords from a JSON structure.

    Walks dicts and lists in place-ish (returns a cleaned copy of containers)
    and drops any ``_BROKEN_SCHEMA_KEYWORDS`` key wherever it appears.  Applied
    to the whole ``/anthropic`` body: the only place these keys legitimately
    appear is inside tool ``input_schema`` objects, and dropping them elsewhere
    would be a no-op, so a blanket recursive strip is safe and simple.
    """
    if isinstance(node, dict):
        return {
            k: _strip_broken_schema_keywords(v)
            for k, v in node.items()
            if k not in _BROKEN_SCHEMA_KEYWORDS
        }
    if isinstance(node, list):
        return [_strip_broken_schema_keywords(v) for v in node]
    return node


def _hoist_system(body: dict) -> dict:
    """Move in-array ``role:system`` messages to the top-level ``system`` field.

    Anthropic's ``system`` accepts a string or a list of text blocks.  We use
    the block form and carry over any ``cache_control`` so prompt caching is
    preserved.  Any pre-existing top-level ``system`` content is kept first,
    then the hoisted turns are appended in their original order.
    """
    messages = body.get("messages")
    if not isinstance(messages, list):
        return body

    system_indices = [
        i
        for i, m in enumerate(messages)
        if isinstance(m, dict) and m.get("role") == "system"
    ]
    if not system_indices:
        return body  # no-op: leave the body untouched

    # Start from any existing top-level system, normalized to a block list.
    blocks: list[dict] = []
    existing = body.get("system")
    if isinstance(existing, str) and existing:
        blocks.append({"type": "text", "text": existing})
    elif isinstance(existing, list):
        blocks.extend(existing)

    for i in system_indices:
        msg = messages[i]
        content = msg.get("content", "")
        cache_control = msg.get("cache_control")
        if isinstance(content, str):
            block = {"type": "text", "text": content}
            if cache_control is not None:
                block["cache_control"] = cache_control
            blocks.append(block)
        elif isinstance(content, list):
            # Already block form (e.g. [{"type":"text","text":...}]).  Carry a
            # message-level cache_control onto the last block if present and the
            # blocks don't already specify their own.
            for j, blk in enumerate(content):
                if not isinstance(blk, dict):
                    blocks.append({"type": "text", "text": str(blk)})
                    continue
                blk = dict(blk)
                if (
                    cache_control is not None
                    and j == len(content) - 1
                    and "cache_control" not in blk
                ):
                    blk["cache_control"] = cache_control
                blocks.append(blk)

    body["system"] = blocks
    body["messages"] = [
        m for idx, m in enumerate(messages) if idx not in set(system_indices)
    ]
    return body


def _inject_prefix(body: dict) -> dict:
    """Prefix a bare ``model`` id with SHIM_FULL_MODEL's provider.

    Guard: if ``model`` already contains ``/`` (already provider-prefixed, e.g.
    opencode's ``openai/gpt-oss-120b``), leave it untouched.  If it is bare and
    matches the bare tail of SHIM_FULL_MODEL, replace it with the full name.
    Any other bare id is prefixed with SHIM_FULL_MODEL's provider so codex's
    stripped name still resolves.
    """
    model = body.get("model")
    if not isinstance(model, str) or "/" in model or not SHIM_FULL_MODEL:
        return body

    # If the bare id is the tail of the configured full model, restore the full
    # model verbatim (handles multi-segment ids like ``org/model``-after-split).
    if SHIM_FULL_MODEL.split("/")[-1] == model:
        body["model"] = SHIM_FULL_MODEL
    else:
        provider = SHIM_FULL_MODEL.split("/", 1)[0]
        body["model"] = f"{provider}/{model}"
    return body


# ---------------------------------------------------------------------------
# Gemini thought_signature capture/restore (the core cross-agent fix).
#
# Gemini 3 requires an opaque ``thought_signature`` to be echoed back on every
# turn after a tool call.  The Model Proxy has no OpenAI field for it, so it
# smuggles the signature INTO the tool call's ``arguments`` as a ``"signature"``
# key.  OpenAI-protocol agents (opencode, codex) parse ``arguments``, keep only
# the real tool inputs, and DROP the unknown ``signature`` when they re-serialize
# the tool call for the next turn — so the next request is missing it and the
# proxy 400s (``missing a 'thought_signature'`` / ``REQUIRED_FIELD_MISSING``).
#
# Verified live (mp-staging, 2026-07-07): turn-2 with the signature dropped 400s
# on BOTH /chat/completions and /responses; turn-2 with it preserved → 200.
#
# The shim is the one place that sees every request AND response, so it restores
# what the agent drops: capture the signature from each response's tool calls
# (keyed by tool-call id), then re-inject it into any later request tool call
# that has the same id but lost the signature.  No-op for models that never emit
# a signature, so it's safe for all /openapi traffic.
_MAX_SIGNATURE_ENTRIES = 4096
_signature_store: "OrderedDict[str, str]" = OrderedDict()


def _sig_store_put(call_id: str, signature: str) -> None:
    if not call_id or not signature:
        return
    # Refresh/insert at the end; evict oldest past the cap (single-trial scale,
    # so this is just a runaway-growth backstop).
    if call_id in _signature_store:
        _signature_store.move_to_end(call_id)
    _signature_store[call_id] = signature
    while len(_signature_store) > _MAX_SIGNATURE_ENTRIES:
        _signature_store.popitem(last=False)


def _iter_tool_calls_for_capture(body: dict):
    """Yield (call_id, arguments_str) for tool calls in a chat.completion response."""
    for choice in body.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        msg = choice.get("message")
        if not isinstance(msg, dict):
            continue
        for tc in msg.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function")
            if not isinstance(fn, dict):
                continue
            args = fn.get("arguments")
            if isinstance(args, str):
                yield tc.get("id"), args


def _capture_signatures(resp_body: dict) -> None:
    """Store any ``signature`` smuggled into a response's tool-call arguments."""
    for call_id, args_str in _iter_tool_calls_for_capture(resp_body):
        try:
            args = json.loads(args_str)
        except (ValueError, TypeError):
            continue
        if isinstance(args, dict) and isinstance(args.get("signature"), str):
            _sig_store_put(call_id, args["signature"])


def _restore_signatures(req_body: dict) -> dict:
    """Re-inject stored signatures into request tool calls that lost them.

    OpenAI chat-completions carry prior tool calls in
    ``messages[].tool_calls[].function.arguments`` (a JSON string).  For each
    such call whose id is in the store but whose arguments lack ``signature``,
    add it back.  Returns the (possibly-mutated) body.
    """
    if not _signature_store:
        return req_body
    messages = req_body.get("messages")
    if not isinstance(messages, list):
        return req_body
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        for tc in msg.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            call_id = tc.get("id")
            signature = _signature_store.get(call_id) if call_id else None
            if not signature:
                continue
            fn = tc.get("function")
            if not isinstance(fn, dict) or not isinstance(fn.get("arguments"), str):
                continue
            try:
                args = json.loads(fn["arguments"])
            except (ValueError, TypeError):
                continue
            if isinstance(args, dict) and "signature" not in args:
                args["signature"] = signature
                fn["arguments"] = json.dumps(args)
    return req_body


# --- OpenAI Responses API (/openapi/responses) ---------------------------
#
# codex forwards through /openapi/responses.  It runs a "clean" model
# (gpt-oss-120b) that emits no gemini ``thought_signature``, so there is nothing
# to capture or restore on this path — the shim relays /responses verbatim via
# _relay_response (only prefix-injecting a bare model id on the request).  The
# only agent that would need signature handling here is
# gemini-on-/responses, but opencode is pinned to /chat/completions
# (_force_openai_compatible in opencode_skills_v3.py), so that combination never
# runs.  And even if it did, the ``function_response.name:
# [REQUIRED_FIELD_MISSING]`` failure (proxy bug #4) blocks gemini on /responses
# regardless — it's a proxy-side converter defect the shim cannot fix from the
# request (``name`` isn't a valid field on ``function_call_output``, so it's
# stripped before conversion).  See PROXY_BUG_REPORT.md bug #4.


def _chat_completion_to_sse(resp: dict) -> list[str]:
    """Convert a non-streaming chat.completion response into SSE data frames.

    Port of streaming_proxy.mjs ``nonStreamingToSSE``.  The Model Proxy's own
    streaming chunks omit the ``choices`` field, which opencode's Zod schema
    rejects; by de-streaming upstream and re-emitting here we guarantee every
    ``chat.completion.chunk`` carries ``choices`` (and a final usage chunk with
    ``choices: []``).  Thinking models sometimes return an empty ``content`` but
    a populated ``reasoning``/``reasoning_content`` — surface that as content so
    the agent doesn't treat the empty turn as "done" and quit.
    """
    cid = resp.get("id") or "chatcmpl-shim"
    created = resp.get("created") or 0
    model = resp.get("model") or ""
    frames: list[str] = []

    for choice in resp.get("choices") or []:
        idx = choice.get("index", 0) if isinstance(choice, dict) else 0
        msg = choice.get("message") if isinstance(choice, dict) else None
        msg = msg if isinstance(msg, dict) else {}
        delta: dict = {}
        if msg.get("role"):
            delta["role"] = msg["role"]
        reasoning = msg.get("reasoning_content") or msg.get("reasoning")
        if msg.get("content"):
            delta["content"] = msg["content"]
        elif not msg.get("tool_calls") and reasoning:
            delta["content"] = reasoning
        if reasoning:
            delta["reasoning_content"] = reasoning
        if msg.get("tool_calls"):
            delta["tool_calls"] = msg["tool_calls"]

        frames.append(
            "data: "
            + json.dumps(
                {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": idx, "delta": delta, "finish_reason": None}],
                }
            )
            + "\n\n"
        )
        frames.append(
            "data: "
            + json.dumps(
                {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [
                        {
                            "index": idx,
                            "delta": {},
                            "finish_reason": choice.get("finish_reason") or "stop"
                            if isinstance(choice, dict)
                            else "stop",
                        }
                    ],
                }
            )
            + "\n\n"
        )

    if resp.get("usage"):
        frames.append(
            "data: "
            + json.dumps(
                {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [],
                    "usage": resp["usage"],
                }
            )
            + "\n\n"
        )

    frames.append("data: [DONE]\n\n")
    return frames


# ---------------------------------------------------------------------------
# Anthropic <-> OpenAI translation (the Claude Code fix).
#
# Claude Code (the real `claude` CLI) speaks the Anthropic protocol on
# /anthropic/v1/messages and requests streaming.  We translate its request to an
# OpenAI /chat/completions body, call the proxy's WORKING /openapi path, then
# rebuild the Anthropic response (SSE or JSON) the CLI expects.  See the
# ANTHROPIC_TRANSLATE note at the top of the file.
# ---------------------------------------------------------------------------


def _anthropic_content_to_text(content: object) -> str:
    """Flatten an Anthropic message ``content`` (str or block list) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "text":
                parts.append(blk.get("text", ""))
            elif isinstance(blk, str):
                parts.append(blk)
        return "".join(parts)
    return ""


def _anthropic_system_to_text(system: object) -> str:
    """Normalize the top-level Anthropic ``system`` (str or block list) to text."""
    return _anthropic_content_to_text(system)


def _tool_result_content_to_text(content: object) -> str:
    """Anthropic tool_result ``content`` -> a plain string for OpenAI's tool role.

    Accepts a string, or a list of blocks (typically ``text`` blocks).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for blk in content:
            if isinstance(blk, dict):
                if blk.get("type") == "text":
                    parts.append(blk.get("text", ""))
                else:
                    # e.g. an image or other block — serialize so nothing is lost.
                    parts.append(json.dumps(blk))
            else:
                parts.append(str(blk))
        return "".join(parts)
    if content is None:
        return ""
    return json.dumps(content)


def _anthropic_to_openai(body: dict) -> dict:
    """Translate an Anthropic /v1/messages body to an OpenAI chat.completions body.

    - top-level ``system`` -> a leading system message.
    - user/assistant text -> role-preserved messages.
    - assistant ``tool_use`` blocks -> ``assistant.tool_calls`` (arguments is the
      JSON-encoded ``input``; a gemini ``signature`` smuggled into ``input`` rides
      along inside ``arguments`` automatically).
    - user ``tool_result`` blocks -> ``{"role":"tool", ...}`` messages.
    - ``thinking``/``redacted_thinking`` blocks -> dropped (not resent upstream).
    - ``tools[].input_schema`` -> ``tools[].function.parameters``.
    - ``tool_choice`` auto/any/tool -> auto/required/{type:function,...}.
    """
    out: dict = {"model": body.get("model")}

    messages: list[dict] = []
    system_text = _anthropic_system_to_text(body.get("system"))
    if system_text:
        messages.append({"role": "system", "content": system_text})

    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")

        # String content: straight through (system-role too — legal in OpenAI).
        if isinstance(content, str):
            messages.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            continue

        if role == "assistant":
            text_parts: list[str] = []
            tool_calls: list[dict] = []
            for blk in content:
                if not isinstance(blk, dict):
                    continue
                btype = blk.get("type")
                if btype == "text":
                    text_parts.append(blk.get("text", ""))
                elif btype == "tool_use":
                    tool_calls.append({
                        "id": blk.get("id"),
                        "type": "function",
                        "function": {
                            "name": blk.get("name"),
                            "arguments": json.dumps(blk.get("input") or {}),
                        },
                    })
                # thinking / redacted_thinking: dropped.
            am: dict = {"role": "assistant"}
            am["content"] = "".join(text_parts)
            if tool_calls:
                am["tool_calls"] = tool_calls
            messages.append(am)
            continue

        # role == "user" (or default): text + tool_result blocks.
        user_text: list[str] = []
        tool_msgs: list[dict] = []
        for blk in content:
            if not isinstance(blk, dict):
                if isinstance(blk, str):
                    user_text.append(blk)
                continue
            btype = blk.get("type")
            if btype == "text":
                user_text.append(blk.get("text", ""))
            elif btype == "tool_result":
                tool_msgs.append({
                    "role": "tool",
                    "tool_call_id": blk.get("tool_use_id"),
                    "content": _tool_result_content_to_text(blk.get("content")),
                })
        if user_text:
            messages.append({"role": role or "user", "content": "".join(user_text)})
        # tool results must follow the assistant tool_calls turn, in order.
        messages.extend(tool_msgs)

    out["messages"] = messages

    # Tools: Anthropic input_schema -> OpenAI function parameters.
    tools = body.get("tools")
    if isinstance(tools, list) and tools:
        out_tools = []
        for t in tools:
            if not isinstance(t, dict):
                continue
            out_tools.append({
                "type": "function",
                "function": {
                    "name": t.get("name"),
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema") or {"type": "object"},
                },
            })
        if out_tools:
            out["tools"] = out_tools

    # tool_choice mapping.
    tc = body.get("tool_choice")
    if isinstance(tc, dict):
        tctype = tc.get("type")
        if tctype == "auto":
            out["tool_choice"] = "auto"
        elif tctype == "any":
            out["tool_choice"] = "required"
        elif tctype == "tool" and tc.get("name"):
            out["tool_choice"] = {
                "type": "function",
                "function": {"name": tc["name"]},
            }

    # Carry sampling / limit params.
    if body.get("max_tokens") is not None:
        out["max_tokens"] = body["max_tokens"]
    if body.get("temperature") is not None:
        out["temperature"] = body["temperature"]
    if body.get("top_p") is not None:
        out["top_p"] = body["top_p"]
    stop = body.get("stop_sequences")
    if stop:
        out["stop"] = stop

    return out


_OPENAI_TO_ANTHROPIC_STOP = {
    "tool_calls": "tool_use",
    "stop": "end_turn",
    "length": "max_tokens",
    "content_filter": "end_turn",
    "function_call": "tool_use",
}


def _openai_choice_to_blocks(msg: dict) -> list[dict]:
    """Build the ordered Anthropic content blocks from an OpenAI choice message.

    Text (or reasoning, when there's no content) becomes a ``text`` block; each
    OpenAI ``tool_calls`` entry becomes a ``tool_use`` block whose ``input`` is
    the parsed ``arguments`` (any gemini ``signature`` inside it is preserved).
    """
    blocks: list[dict] = []
    content = msg.get("content")
    reasoning = msg.get("reasoning_content") or msg.get("reasoning")
    text = content if content else (reasoning if not msg.get("tool_calls") else "")
    if text:
        blocks.append({"type": "text", "text": text})
    for tc in msg.get("tool_calls") or []:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except (ValueError, TypeError):
            args = {}
        if not isinstance(args, dict):
            args = {}
        blocks.append({
            "type": "tool_use",
            "id": tc.get("id"),
            "name": fn.get("name"),
            "input": args,
        })
    return blocks


def _openai_usage_to_anthropic(usage: dict | None) -> dict:
    """Map an OpenAI usage object to the Anthropic usage fields harbor reads."""
    usage = usage or {}
    return {
        "input_tokens": usage.get("prompt_tokens", 0),
        "output_tokens": usage.get("completion_tokens", 0),
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }


def _openai_to_anthropic_message(resp: dict) -> dict:
    """Assemble a full (non-streaming) Anthropic ``message`` JSON from a
    chat.completion response."""
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") if isinstance(choice, dict) else {}
    msg = msg if isinstance(msg, dict) else {}
    blocks = _openai_choice_to_blocks(msg)
    stop_reason = _OPENAI_TO_ANTHROPIC_STOP.get(
        choice.get("finish_reason") if isinstance(choice, dict) else None,
        "end_turn",
    )
    return {
        "id": resp.get("id") or "msg_shim",
        "type": "message",
        "role": "assistant",
        "model": resp.get("model") or "",
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": _openai_usage_to_anthropic(resp.get("usage")),
    }


def _sse(event: str, data: dict) -> str:
    """Format one Anthropic SSE frame (named event + JSON data)."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _openai_to_anthropic_sse(resp: dict) -> list[str]:
    """Convert a chat.completion response into the Anthropic streaming event
    sequence the `claude` CLI expects.

    message_start -> (per block: content_block_start / _delta / _stop) ->
    message_delta (stop_reason + output usage) -> message_stop.
    """
    message = _openai_to_anthropic_message(resp)
    blocks = message["content"]
    frames: list[str] = []

    # message_start carries the shell with empty content + input usage.
    start_msg = dict(message)
    start_msg["content"] = []
    start_msg["stop_reason"] = None
    start_msg["usage"] = {
        "input_tokens": message["usage"]["input_tokens"],
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    frames.append(_sse("message_start", {"type": "message_start",
                                         "message": start_msg}))

    for idx, block in enumerate(blocks):
        if block["type"] == "text":
            frames.append(_sse("content_block_start", {
                "type": "content_block_start", "index": idx,
                "content_block": {"type": "text", "text": ""}}))
            if block["text"]:
                frames.append(_sse("content_block_delta", {
                    "type": "content_block_delta", "index": idx,
                    "delta": {"type": "text_delta", "text": block["text"]}}))
            frames.append(_sse("content_block_stop", {
                "type": "content_block_stop", "index": idx}))
        elif block["type"] == "tool_use":
            frames.append(_sse("content_block_start", {
                "type": "content_block_start", "index": idx,
                "content_block": {"type": "tool_use", "id": block["id"],
                                  "name": block["name"], "input": {}}}))
            frames.append(_sse("content_block_delta", {
                "type": "content_block_delta", "index": idx,
                "delta": {"type": "input_json_delta",
                          "partial_json": json.dumps(block["input"])}}))
            frames.append(_sse("content_block_stop", {
                "type": "content_block_stop", "index": idx}))

    frames.append(_sse("message_delta", {
        "type": "message_delta",
        "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
        "usage": {"output_tokens": message["usage"]["output_tokens"]}}))
    frames.append(_sse("message_stop", {"type": "message_stop"}))
    return frames


class ShimHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Quieter default logging (BaseHTTPRequestHandler logs every request).
    def log_message(self, fmt, *args):  # noqa: N802 (stdlib signature)
        return

    def handle(self):
        """Swallow client-side disconnects on the keep-alive request loop.

        When a client (e.g. an agent, or curl piped to ``head``) closes a
        kept-alive connection, the stdlib's request loop raises
        ConnectionResetError/BrokenPipeError while reading the next request
        line.  That is benign but otherwise dumps a traceback to stderr; catch
        it so the shim log stays clean.
        """
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass

    def _send_plain(self, code: int, text: str = "") -> None:
        payload = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def do_GET(self):  # noqa: N802
        if self.path == "/healthz" or self.path == "/healthz/":
            self._send_plain(200, "ok")
            return
        self._forward()

    def do_POST(self):  # noqa: N802
        self._forward()

    def do_PUT(self):  # noqa: N802
        self._forward()

    def do_DELETE(self):  # noqa: N802
        self._forward()

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _transform_body(self, path: str, raw: bytes) -> bytes:
        """Apply the path-scoped transform; return possibly-rewritten bytes.

        On any parse/transform error, fall back to the original bytes so the
        request is at least forwarded verbatim rather than dropped.
        """
        if not raw:
            return raw
        is_anthropic = path.startswith("/anthropic")
        is_openapi = path.startswith("/openapi")
        if not (is_anthropic or is_openapi):
            return raw
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return raw
        if not isinstance(body, dict):
            return raw
        try:
            if is_anthropic:
                body = _hoist_system(body)
                body = _strip_broken_schema_keywords(body)
            else:
                body = _inject_prefix(body)
                # Restore any gemini thought_signature the agent dropped from a
                # prior tool call (see _restore_signatures).  Applies to all
                # /openapi request bodies; no-op when the store is empty.  This is
                # only load-bearing on chat/completions (opencode+gemini); codex's
                # /responses traffic carries no signatures, so it's a no-op there.
                body = _restore_signatures(body)
                if self._is_chat_completions(path):
                    # De-stream upstream so we can re-emit choices-bearing SSE
                    # chunks and capture signatures from the buffered response.
                    body["stream"] = False
                    for field in ("max_tokens", "max_completion_tokens"):
                        val = body.get(field)
                        if isinstance(val, (int, float)) and val < MIN_MAX_TOKENS:
                            body[field] = MIN_MAX_TOKENS
                    if (
                        body.get("max_tokens") is None
                        and body.get("max_completion_tokens") is None
                    ):
                        body["max_tokens"] = MIN_MAX_TOKENS
        except Exception as exc:  # never let a transform bug drop the request
            _log(f"transform error on {path}: {exc!r}; forwarding verbatim")
            return raw
        return json.dumps(body).encode("utf-8")

    @staticmethod
    def _is_chat_completions(path: str) -> bool:
        return path.split("?", 1)[0].rstrip("/").endswith("/openapi/chat/completions")

    @staticmethod
    def _is_anthropic_messages(path: str) -> bool:
        """POST /anthropic/v1/messages (NOT .../count_tokens) — the translate path."""
        return path.split("?", 1)[0].rstrip("/").endswith("/anthropic/v1/messages")

    def _auth_headers(self, path: str) -> dict[str, str]:
        """Attach the proxy credential appropriate to the endpoint."""
        if not MODEL_PROXY_API_KEY:
            return {}
        if path.startswith("/anthropic"):
            return {"x-api-key": MODEL_PROXY_API_KEY}
        # /openapi and everything else use Bearer auth.
        return {"Authorization": f"Bearer {MODEL_PROXY_API_KEY}"}

    def _log_access(self, status: int, err_body: bytes | None = None) -> None:
        """Emit an access-log line for the in-flight request, once.

        Reads the (method, path, start-time) stashed by the forward path and
        guards against double-logging when several terminal points could fire.
        """
        if getattr(self, "_access_logged", False):
            return
        self._access_logged = True
        _access_log(
            getattr(self, "_req_method", self.command),
            getattr(self, "_req_path", self.path),
            status,
            getattr(self, "_req_started", time.monotonic()),
            err_body,
        )

    def _forward(self) -> None:
        if not MODEL_PROXY_URL:
            self._send_plain(502, "proxy_shim: MODEL_PROXY_URL not configured")
            return

        path = self.path
        raw = self._read_body()

        self._req_started = time.monotonic()
        self._req_method = self.command
        self._req_path = path
        self._access_logged = False

        # Claude Code fix: translate /anthropic/v1/messages to the working
        # /openapi/chat/completions path and rebuild the Anthropic response.
        # count_tokens and other /anthropic/* paths fall through to the verbatim
        # (hoist+strip) forward below.
        if ANTHROPIC_TRANSLATE and self._is_anthropic_messages(path):
            self._forward_anthropic_translated(raw)
            return

        out_body = self._transform_body(path, raw)

        # For chat/completions we de-streamed upstream (stream=False) so we can
        # capture signatures and re-emit choices-bearing SSE.  Remember whether
        # the client originally asked for a stream, to know how to reply.
        is_chat = self._is_chat_completions(path)
        client_wanted_stream = False
        if is_chat and raw:
            try:
                client_wanted_stream = json.loads(raw).get("stream", True) is not False
            except (ValueError, UnicodeDecodeError):
                client_wanted_stream = True

        # Rebuild forwarded headers: drop hop-by-hop + client creds, keep rest.
        fwd_headers: dict[str, str] = {}
        for key, value in self.headers.items():
            if key.lower() in _DROP_REQUEST_HEADERS:
                continue
            fwd_headers[key] = value
        fwd_headers.update(self._auth_headers(path))

        url = f"{MODEL_PROXY_URL}{path}"
        req = Request(url, data=out_body or None, method=self.command)
        for key, value in fwd_headers.items():
            req.add_header(key, value)

        try:
            upstream = urlopen(  # noqa: S310 (trusted URL)
                req, timeout=600, context=_SSL_CONTEXT
            )
        except HTTPError as exc:
            # Upstream returned a non-2xx: read the error body once so we can
            # log its reason (rate_limit_error, quota, ...) and relay it.  Error
            # bodies aren't SSE, so a buffered _send_bytes is fine here.
            status = getattr(exc, "code", 502) or 502
            try:
                err_body = exc.read()
            except Exception:  # noqa: BLE001
                err_body = b""
            self._log_access(status, err_body)
            self._send_bytes(status, exc.headers.get("Content-Type"), err_body)
            return
        except URLError as exc:
            _log(f"upstream connection error for {url}: {exc!r}")
            self._log_access(502)
            self._send_plain(502, f"proxy_shim upstream error: {exc}")
            return

        if is_chat:
            self._relay_chat_completions(upstream, client_wanted_stream)
        else:
            # Everything else (including /openapi/responses) is relayed verbatim.
            self._log_access(getattr(upstream, "status", None) or upstream.getcode())
            self._relay_response(upstream)

    def _forward_anthropic_translated(self, raw: bytes) -> None:
        """Translate an Anthropic /v1/messages request -> OpenAI, call the proxy's
        /openapi/chat/completions, and rebuild the Anthropic response.

        On any translation error, fall back to the verbatim (hoist+strip) forward
        so the request is never dropped.
        """
        try:
            body = json.loads(raw) if raw else {}
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._fallback_anthropic_verbatim(raw)
            return

        # Did the client ask for a stream?  Claude Code sets stream:true.
        client_wanted_stream = body.get("stream", False) is True

        try:
            openai_body = _anthropic_to_openai(body)
            openai_body = _restore_signatures(openai_body)  # backup for the signature
            openai_body["stream"] = False  # de-stream upstream; we re-emit
            mt = openai_body.get("max_tokens")
            if not isinstance(mt, (int, float)) or mt < MIN_MAX_TOKENS:
                openai_body["max_tokens"] = MIN_MAX_TOKENS
        except Exception as exc:  # never drop the request on a translate bug
            _log(f"anthropic->openai translate error: {exc!r}; forwarding verbatim")
            self._fallback_anthropic_verbatim(raw)
            return

        url = f"{MODEL_PROXY_URL}/openapi/chat/completions"
        data = json.dumps(openai_body).encode("utf-8")
        req = Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {MODEL_PROXY_API_KEY}")

        try:
            upstream = urlopen(req, timeout=600, context=_SSL_CONTEXT)  # noqa: S310
        except HTTPError as exc:
            # Relay the upstream error, but shape it as an Anthropic error body.
            self._send_anthropic_error(exc)
            return
        except URLError as exc:
            _log(f"upstream error for {url}: {exc!r}")
            self._send_plain(502, f"proxy_shim upstream error: {exc}")
            return

        try:
            body_bytes = upstream.read()
        finally:
            try:
                upstream.close()
            except Exception:
                pass

        self._log_access(getattr(upstream, "status", None) or upstream.getcode())

        try:
            resp_json = json.loads(body_bytes)
        except (ValueError, UnicodeDecodeError):
            self._send_bytes(502, "application/json", body_bytes)
            return

        if isinstance(resp_json, dict):
            try:
                _capture_signatures(resp_json)
            except Exception as exc:  # never let capture break the response
                _log(f"signature capture error: {exc!r}")

        if client_wanted_stream:
            payload = "".join(_openai_to_anthropic_sse(resp_json)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            message = _openai_to_anthropic_message(resp_json)
            self._send_bytes(200, "application/json",
                             json.dumps(message).encode("utf-8"))

    def _fallback_anthropic_verbatim(self, raw: bytes) -> None:
        """Forward an /anthropic/v1/messages request the old way (hoist+strip).

        Used when translation can't proceed (unparseable body or a translate
        error), so the request is still served rather than dropped.
        """
        path = "/anthropic/v1/messages"
        out_body = self._transform_body(path, raw)
        fwd_headers = {"Content-Type": "application/json"}
        fwd_headers.update(self._auth_headers(path))
        req = Request(f"{MODEL_PROXY_URL}{path}", data=out_body or None, method="POST")
        for key, value in fwd_headers.items():
            req.add_header(key, value)
        try:
            upstream = urlopen(req, timeout=600, context=_SSL_CONTEXT)  # noqa: S310
        except HTTPError as exc:
            self._relay_response(exc)
            return
        except URLError as exc:
            self._send_plain(502, f"proxy_shim upstream error: {exc}")
            return
        self._relay_response(upstream)

    def _send_anthropic_error(self, exc: HTTPError) -> None:
        """Relay an upstream HTTPError, preserving its status and body.

        The upstream body is already an OpenAI-style error; Claude Code tolerates
        an ``{"type":"error","error":{...}}`` envelope, so wrap it if it isn't one.
        """
        try:
            body_bytes = exc.read()
        except Exception:
            body_bytes = b""
        status = getattr(exc, "code", 502) or 502
        self._log_access(status, body_bytes)
        self._send_bytes(status, "application/json", body_bytes or b"{}")

    def _relay_chat_completions(self, resp, client_wanted_stream: bool) -> None:
        """Buffer a de-streamed chat.completion, capture signatures, reply.

        The upstream request was forced to ``stream=false``, so the response is
        a single JSON object.  We read it fully, capture any smuggled gemini
        signatures from its tool calls, then either re-emit choices-bearing SSE
        (if the client asked for a stream) or pass the JSON through.
        """
        status = getattr(resp, "status", None) or resp.getcode()
        try:
            body_bytes = resp.read()
        except Exception as exc:  # noqa: BLE001
            _log(f"error reading chat/completions upstream: {exc!r}")
            self._log_access(502)
            self._send_plain(502, f"proxy_shim upstream read error: {exc}")
            return
        finally:
            try:
                resp.close()
            except Exception:
                pass

        self._log_access(status, body_bytes)

        # Non-200 or unparseable: relay verbatim (preserve upstream error body).
        if status != 200:
            self._send_bytes(status, resp.headers.get("Content-Type"), body_bytes)
            return
        try:
            resp_json = json.loads(body_bytes)
        except (ValueError, UnicodeDecodeError):
            self._send_bytes(status, resp.headers.get("Content-Type"), body_bytes)
            return

        if isinstance(resp_json, dict):
            try:
                _capture_signatures(resp_json)
            except Exception as exc:  # never let capture break the response
                _log(f"signature capture error: {exc!r}")

        if not client_wanted_stream or not isinstance(resp_json, dict):
            self._send_bytes(200, "application/json", body_bytes)
            return

        # Re-emit as SSE chunks (with choices) for opencode's Zod schema.
        payload = "".join(_chat_completion_to_sse(resp_json)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_bytes(self, code: int, content_type: str | None, payload: bytes) -> None:
        self.send_response(code)
        self.send_header(
            "Content-Type", content_type or "application/json"
        )
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            if payload:
                self.wfile.write(payload)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _relay_response(self, resp) -> None:
        """Stream an upstream response (or HTTPError) back to the client.

        Chunks are relayed as they arrive so SSE (``text/event-stream``) is not
        buffered.  We force chunked transfer-encoding since the upstream length
        is unknown when streaming.
        """
        status = getattr(resp, "status", None) or resp.getcode()
        # Guarded: the main forward path logs before calling us, so this only
        # fires for callers that don't (e.g. the anthropic verbatim fallback).
        self._log_access(status)
        self.send_response(status)

        headers = resp.headers
        for key, value in headers.items():
            if key.lower() in _DROP_RESPONSE_HEADERS:
                continue
            self.send_header(key, value)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        # Relay one underlying read at a time.  ``read(n)`` against a chunked
        # upstream blocks until it has accumulated n bytes (or EOF), which would
        # buffer the whole SSE stream; ``read1`` returns a single read as soon
        # as data is available, so events relay live.  HTTPError bodies may lack
        # read1 — fall back to a small read() there (error bodies aren't SSE).
        read1 = getattr(resp, "read1", None)
        read_chunk = read1 if callable(read1) else lambda n: resp.read(n)
        try:
            while True:
                chunk = read_chunk(8192)
                if not chunk:
                    break
                size = f"{len(chunk):X}\r\n".encode("ascii")
                self.wfile.write(size)
                self.wfile.write(chunk)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # client hung up mid-stream; nothing to do
        finally:
            try:
                resp.close()
            except Exception:
                pass


def main() -> None:
    _log(
        f"starting on 0.0.0.0:{SHIM_PORT} -> {MODEL_PROXY_URL or '(unset)'} "
        f"(full model: {SHIM_FULL_MODEL or '(unset)'})"
    )
    server = ThreadingHTTPServer(("0.0.0.0", SHIM_PORT), ShimHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
