/**
 * Minimal Node.js reverse proxy that fixes the Kaggle Model Proxy's streaming
 * responses.  Run inside the task container so it's accessible at 127.0.0.1.
 *
 * The Model Proxy returns chat.completion.chunk objects without the `choices`
 * field, causing OpenCode's Zod validation to reject them.  This proxy:
 *   1. Intercepts streaming chat-completion requests
 *   2. Converts them to non-streaming (stream: false)
 *   3. Gets the complete response from the upstream
 *   4. Converts it to properly formatted SSE chunks with `choices`
 *
 * Usage:
 *   node streaming_proxy.mjs &
 *   # Then set OPENAI_BASE_URL=http://127.0.0.1:9090
 */

import http from "node:http";
import https from "node:https";

const UPSTREAM_BASE = (process.env.MODEL_PROXY_URL || "").replace(/\/$/, "") + "/openapi";
const IS_HTTPS = UPSTREAM_BASE.startsWith("https:");
const PORT = parseInt(process.env.STREAMING_PROXY_PORT || "9090", 10);
const httpModule = IS_HTTPS ? https : http;

// Minimum output token budget to enforce on every chat-completion request.
// Thinking models (e.g. gemini-3-flash) spend output tokens on hidden
// reasoning before emitting content; a small or unset max_tokens lets them
// hit the limit on reasoning alone and return an empty completion.  We bump
// any lower/unset value up to this floor so they have room to reason AND
// answer.  Override via MIN_MAX_TOKENS.
const MIN_MAX_TOKENS = parseInt(process.env.MIN_MAX_TOKENS || "8192", 10);

if (!process.env.MODEL_PROXY_URL) {
  console.error("[streaming-proxy] ERROR: MODEL_PROXY_URL is not set");
  process.exit(1);
}

/**
 * Convert a non-streaming chat completion response to SSE data frames.
 */
function nonStreamingToSSE(resp) {
  const id = resp.id || `chatcmpl-${Math.random().toString(36).slice(2)}`;
  const created = resp.created || Math.floor(Date.now() / 1000);
  const model = resp.model || "";
  const frames = [];

  for (const choice of resp.choices || []) {
    const idx = choice.index ?? 0;
    const msg = choice.message || {};
    const delta = {};
    if (msg.role) delta.role = msg.role;
    // Fall back to reasoning text when there's no content.  Thinking models
    // (e.g. gemini-3-flash) sometimes return an assistant turn whose visible
    // content is empty but whose reasoning carries the actual response — if
    // we forward an empty delta, the agent treats it as "done" and quits
    // without acting.  Surfacing the reasoning as content keeps it moving.
    if (msg.content) {
      delta.content = msg.content;
    } else if (!msg.tool_calls && (msg.reasoning_content || msg.reasoning)) {
      delta.content = msg.reasoning_content || msg.reasoning;
    }
    if (msg.reasoning_content || msg.reasoning)
      delta.reasoning_content = msg.reasoning_content || msg.reasoning;
    if (msg.tool_calls) delta.tool_calls = msg.tool_calls;

    // content chunk
    frames.push(
      `data: ${JSON.stringify({
        id,
        object: "chat.completion.chunk",
        created,
        model,
        choices: [{ index: idx, delta, finish_reason: null }],
      })}\n\n`
    );

    // finish chunk
    frames.push(
      `data: ${JSON.stringify({
        id,
        object: "chat.completion.chunk",
        created,
        model,
        choices: [
          {
            index: idx,
            delta: {},
            finish_reason: choice.finish_reason || "stop",
          },
        ],
      })}\n\n`
    );
  }

  // usage chunk (must include choices: [] for OpenCode's Zod schema)
  if (resp.usage) {
    frames.push(
      `data: ${JSON.stringify({
        id,
        object: "chat.completion.chunk",
        created,
        model,
        choices: [],
        usage: resp.usage,
      })}\n\n`
    );
  }

  frames.push("data: [DONE]\n\n");
  return frames;
}

const server = http.createServer(async (req, res) => {
  // Health check
  if (req.url === "/health") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok" }));
    return;
  }

  // Pass through non-chat-completions
  if (!req.url?.replace(/\/$/, "").endsWith("/chat/completions")) {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const body = Buffer.concat(chunks);
    const upstreamUrl = new URL(req.url.replace(/^\//, ""), UPSTREAM_BASE + "/");

    const upstreamReq = httpModule.request(
      upstreamUrl,
      {
        method: req.method,
        headers: { ...req.headers, host: upstreamUrl.host },
      },
      (upstreamRes) => {
        res.writeHead(upstreamRes.statusCode, upstreamRes.headers);
        upstreamRes.pipe(res);
      }
    );
    upstreamReq.on("error", (e) => {
      res.writeHead(502);
      res.end(`Upstream error: ${e.message}`);
    });
    upstreamReq.end(body);
    return;
  }

  // --- Chat completions ---
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const rawBody = Buffer.concat(chunks);
  let body;
  try {
    body = JSON.parse(rawBody.toString());
  } catch {
    res.writeHead(400);
    res.end("Invalid JSON");
    return;
  }

  const wasStreaming = body.stream !== false;
  body.stream = false; // Force non-streaming

  // Enforce a minimum output token budget so thinking models have room to
  // reason and still emit content.  Covers both the OpenAI-style max_tokens
  // and the newer max_completion_tokens field.
  for (const field of ["max_tokens", "max_completion_tokens"]) {
    if (typeof body[field] === "number" && body[field] < MIN_MAX_TOKENS) {
      body[field] = MIN_MAX_TOKENS;
    }
  }
  if (
    body.max_tokens === undefined &&
    body.max_completion_tokens === undefined
  ) {
    body.max_tokens = MIN_MAX_TOKENS;
  }

  const upstreamUrl = new URL("chat/completions", UPSTREAM_BASE + "/");
  const upstreamBody = JSON.stringify(body);

  const upstreamReq = httpModule.request(
    upstreamUrl,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Content-Length": Buffer.byteLength(upstreamBody),
        ...(req.headers.authorization
          ? { Authorization: req.headers.authorization }
          : {}),
      },
    },
    (upstreamRes) => {
      const respChunks = [];
      upstreamRes.on("data", (c) => respChunks.push(c));
      upstreamRes.on("end", () => {
        const respBody = Buffer.concat(respChunks).toString();

        if (upstreamRes.statusCode !== 200) {
          res.writeHead(upstreamRes.statusCode, upstreamRes.headers);
          res.end(respBody);
          return;
        }

        let respData;
        try {
          respData = JSON.parse(respBody);
        } catch {
          res.writeHead(502);
          res.end(`Invalid upstream JSON: ${respBody.slice(0, 200)}`);
          return;
        }

        // Detect a response with no usable assistant output: no content, no
        // reasoning, and no tool calls on any choice.  This happens when a
        // thinking model exhausts its output budget on hidden reasoning and
        // returns finish_reason "length"/"MAX_TOKENS" with an empty message.
        // Forwarding it makes the agent silently "finish" without acting, so
        // fail loudly instead with the raw upstream body for diagnosis.
        const hasUsableOutput = (respData.choices || []).some((choice) => {
          const msg = choice.message || {};
          return Boolean(
            msg.content ||
              msg.reasoning_content ||
              msg.reasoning ||
              (msg.tool_calls && msg.tool_calls.length)
          );
        });
        if (!hasUsableOutput) {
          res.writeHead(502, { "Content-Type": "application/json" });
          res.end(
            JSON.stringify({
              error: {
                message:
                  "Upstream returned no usable assistant output (empty " +
                  "content/reasoning/tool_calls). The model likely hit its " +
                  "output token limit on hidden reasoning. Raw upstream " +
                  "response follows.",
                type: "empty_completion",
                upstream: respData,
              },
            })
          );
          return;
        }

        // Non-streaming passthrough
        if (!wasStreaming) {
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(JSON.stringify(respData));
          return;
        }

        // Convert to streaming SSE
        res.writeHead(200, {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        });

        for (const frame of nonStreamingToSSE(respData)) {
          res.write(frame);
        }
        res.end();
      });
    }
  );

  upstreamReq.on("error", (e) => {
    res.writeHead(502);
    res.end(`Upstream error: ${e.message}`);
  });
  upstreamReq.end(upstreamBody);
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(
    `[streaming-proxy] Proxying ${UPSTREAM_BASE} -> http://127.0.0.1:${PORT}`
  );
});
