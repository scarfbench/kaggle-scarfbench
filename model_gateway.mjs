#!/usr/bin/env node
/**
 * Kaggle Model Gateway — local HTTP server that speaks multiple LLM API
 * protocols and routes through kaggle_benchmarks.llm under the hood.
 *
 * Exposes:
 *   POST /v1/chat/completions   — OpenAI Chat Completions API
 *   POST /v1/messages           — Anthropic Messages API
 *   GET  /v1/models             — Model list
 *   GET  /health                 — Health check
 *
 * Usage:
 *   node model_gateway.mjs &
 *   # Then point agents at http://127.0.0.1:9090
 *
 * Environment:
 *   MODEL_GATEWAY_PORT  — Port to listen on (default 9090)
 *   LLM_DEFAULT         — Model identifier (e.g. "zai/glm-5")
 *   MODEL_PROXY_API_KEY — Kaggle proxy API key
 *   MODEL_PROXY_URL     — Kaggle proxy base URL
 */

import http from "node:http";
import { execSync, spawn } from "node:child_process";

const PORT = parseInt(process.env.MODEL_GATEWAY_PORT || "9090", 10);
const LLM_DEFAULT = process.env.LLM_DEFAULT || "unknown";
const API_KEY = process.env.MODEL_PROXY_API_KEY || "";

// ---------------------------------------------------------------------------
// Python bridge — call kaggle_benchmarks.llm via a subprocess
// ---------------------------------------------------------------------------

/**
 * Call kaggle_benchmarks.llm.invoke() and return the response.
 *
 * We use a Python subprocess because kbench is a Python SDK — there's no
 * way to call it directly from Node.js.  Each call spawns a short-lived
 * Python process that:
 *   1. Constructs messages from the JSON we pass via stdin
 *   2. Calls kbench.llm.invoke()
 *   3. Prints the result as JSON to stdout
 *
 * For performance, we cache the Python template and only vary the messages
 * payload per request.
 */
const PYTHON_SCRIPT = `
import sys
import json
import os

# Suppress kbench logging
os.environ.setdefault("KBCONFIG_QUIET", "1")

import kaggle_benchmarks as kbench
from kaggle_benchmarks.messages import Message
from kaggle_benchmarks.actors import system as system_actor, user as user_actor, assistant as assistant_actor

def main():
    payload = json.load(sys.stdin)
    messages_raw = payload.get("messages", [])
    system_text = payload.get("system")
    stream = payload.get("stream", False)
    model = payload.get("model", os.environ.get("LLM_DEFAULT", ""))
    max_tokens = payload.get("max_tokens")
    temperature = payload.get("temperature")

    # Build kbench messages
    messages = []
    for msg in messages_raw:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if isinstance(content, list):
            # Extract text from content blocks
            content = " ".join(
                b.get("text", "") for b in content if b.get("type") == "text"
            )
        if role == "system":
            if not system_text:
                system_text = content
            continue  # system goes separately
        elif role == "user":
            messages.append(Message(sender=user_actor, content=content))
        elif role == "assistant":
            messages.append(Message(sender=assistant_actor, content=content))

    kwargs = {}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    if temperature is not None:
        kwargs["temperature"] = temperature

    try:
        if stream:
            # For streaming, we still do a non-streaming call and emit SSE.
            # kbench's streaming API is iterator-based and harder to bridge
            # across a subprocess boundary.  This works for the initial
            # implementation.
            result = kbench.llm.invoke(messages=messages, system=system_text, **kwargs)
            content = result.content if hasattr(result, "content") else str(result)
            # Emit as a single SSE chunk
            out = {"content": content, "stream": True}
        else:
            result = kbench.llm.invoke(messages=messages, system=system_text, **kwargs)
            content = result.content if hasattr(result, "content") else str(result)
            reasoning = result.reasoning_traces if hasattr(result, "reasoning_traces") else None
            tool_calls = result.tool_calls if hasattr(result, "tool_calls") else None
            out = {
                "content": content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
            }
        json.dump(out, sys.stdout)
    except Exception as e:
        json.dump({"error": str(e)}, sys.stdout)
        sys.exit(1)

main()
`;

/**
 * Invoke kbench.llm via Python subprocess.
 */
function invokeKbench(payload) {
  return new Promise((resolve, reject) => {
    const proc = spawn("python3", ["-c", PYTHON_SCRIPT], {
      env: { ...process.env },
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";
    proc.stdout.on("data", (d) => (stdout += d));
    proc.stderr.on("data", (d) => (stderr += d));
    proc.on("close", (code) => {
      if (code !== 0) {
        reject(new Error(`kbench exited ${code}: ${stderr.slice(0, 500)}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch {
        reject(new Error(`Invalid kbench output: ${stdout.slice(0, 200)}`));
      }
    });
    proc.on("error", reject);
    proc.stdin.write(JSON.stringify(payload));
    proc.stdin.end();
  });
}

// ---------------------------------------------------------------------------
// Protocol converters
// ---------------------------------------------------------------------------

/**
 * Convert OpenAI Chat Completions request → kbench payload.
 */
function openaiToKbench(body) {
  return {
    messages: body.messages || [],
    system: body.messages?.find((m) => m.role === "system")?.content || null,
    model: body.model,
    max_tokens: body.max_tokens,
    temperature: body.temperature,
    stream: body.stream || false,
  };
}

/**
 * Convert kbench response → OpenAI Chat Completions response.
 */
function kbenchToOpenAI(result, model, stream) {
  if (result.error) {
    return {
      error: { message: result.error, type: "api_error", code: null },
    };
  }

  const content = result.content || "";
  const id = `chatcmpl-${Date.now().toString(36)}`;
  const created = Math.floor(Date.now() / 1000);

  if (stream) {
    // Return SSE frames as array
    const frames = [];
    // Start chunk
    frames.push({
      id,
      object: "chat.completion.chunk",
      created,
      model,
      choices: [
        {
          index: 0,
          delta: { role: "assistant", content: "" },
          finish_reason: null,
        },
      ],
    });
    // Content chunk
    if (content) {
      frames.push({
        id,
        object: "chat.completion.chunk",
        created,
        model,
        choices: [
          { index: 0, delta: { content }, finish_reason: null },
        ],
      });
    }
    // Finish chunk
    frames.push({
      id,
      object: "chat.completion.chunk",
      created,
      model,
      choices: [{ index: 0, delta: {}, finish_reason: "stop" }],
    });
    return frames;
  }

  // Non-streaming
  const message = { role: "assistant", content };
  if (result.tool_calls?.length) {
    message.tool_calls = result.tool_calls;
  }

  return {
    id,
    object: "chat.completion",
    created,
    model,
    choices: [
      {
        index: 0,
        message,
        finish_reason: result.tool_calls?.length ? "tool_calls" : "stop",
      },
    ],
    usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 },
  };
}

/**
 * Convert Anthropic Messages API request → kbench payload.
 */
function anthropicToKbench(body) {
  const messages = [];

  // System message goes separately
  let system = null;
  if (body.system) {
    system = Array.isArray(body.system)
      ? body.system.map((s) => s.text).join("\n")
      : body.system;
  }

  // Conversation messages
  for (const msg of body.messages || []) {
    if (msg.role === "user") {
      const content = Array.isArray(msg.content)
        ? msg.content.map((c) => (c.type === "text" ? c.text : "")).join("")
        : msg.content;
      messages.push({ role: "user", content });
    } else if (msg.role === "assistant") {
      let content = "";
      const toolCalls = [];
      if (Array.isArray(msg.content)) {
        for (const block of msg.content) {
          if (block.type === "text") content += block.text;
          if (block.type === "tool_use") {
            toolCalls.push({
              id: block.id,
              type: "function",
              function: {
                name: block.name,
                arguments:
                  typeof block.input === "string"
                    ? block.input
                    : JSON.stringify(block.input),
              },
            });
          }
        }
      } else {
        content = msg.content || "";
      }
      const assistantMsg = { role: "assistant", content: content || null };
      if (toolCalls.length) assistantMsg.tool_calls = toolCalls;
      messages.push(assistantMsg);
    }
  }

  return {
    messages,
    system,
    model: body.model,
    max_tokens: body.max_tokens,
    temperature: body.temperature,
    stream: body.stream || false,
  };
}

/**
 * Convert kbench response → Anthropic Messages API response.
 */
function kbenchToAnthropic(result, model, stream) {
  if (result.error) {
    return {
      type: "error",
      error: { type: "api_error", message: result.error },
    };
  }

  const content = result.content || "";
  const id = `msg_${Date.now().toString(36)}`;

  if (stream) {
    // Return SSE events as array
    const events = [];
    events.push({
      type: "message_start",
      message: {
        id,
        type: "message",
        role: "assistant",
        model,
        content: [],
        stop_reason: null,
        stop_sequence: null,
        usage: { input_tokens: 0, output_tokens: 0 },
      },
    });
    events.push({
      type: "content_block_start",
      index: 0,
      content_block: { type: "text", text: "" },
    });
    if (content) {
      events.push({
        type: "content_block_delta",
        index: 0,
        delta: { type: "text_delta", text: content },
      });
    }
    events.push({ type: "content_block_stop", index: 0 });
    events.push({
      type: "message_delta",
      delta: { stop_reason: "end_turn", stop_sequence: null },
      usage: { output_tokens: 0 },
    });
    return events;
  }

  // Non-streaming
  const contentBlocks = [];
  if (content) {
    contentBlocks.push({ type: "text", text: content });
  }
  if (result.tool_calls?.length) {
    for (const tc of result.tool_calls) {
      contentBlocks.push({
        type: "tool_use",
        id: tc.id || `toolu_${Date.now()}`,
        name: tc.function?.name || "",
        input: JSON.parse(tc.function?.arguments || "{}"),
      });
    }
  }
  if (!contentBlocks.length) {
    contentBlocks.push({ type: "text", text: "" });
  }

  return {
    id,
    type: "message",
    role: "assistant",
    model,
    content: contentBlocks,
    stop_reason: result.tool_calls?.length ? "tool_use" : "end_turn",
    stop_sequence: null,
    usage: { input_tokens: 0, output_tokens: 0 },
  };
}

// ---------------------------------------------------------------------------
// HTTP server
// ---------------------------------------------------------------------------

const server = http.createServer(async (req, res) => {
  // Health check
  if (req.url === "/health") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok", model: LLM_DEFAULT }));
    return;
  }

  // Model list
  if (req.url === "/v1/models" || req.url === "/v1/models/") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(
      JSON.stringify({
        object: "list",
        data: [
          {
            id: LLM_DEFAULT,
            object: "model",
            created: Math.floor(Date.now() / 1000),
            owned_by: "kaggle",
          },
        ],
      })
    );
    return;
  }

  // Read request body
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const rawBody = Buffer.concat(chunks);

  // OpenAI Chat Completions
  if (req.url?.replace(/\/$/, "").endsWith("/v1/chat/completions")) {
    let body;
    try {
      body = JSON.parse(rawBody.toString());
    } catch {
      res.writeHead(400);
      res.end("Invalid JSON");
      return;
    }

    const model = body.model || LLM_DEFAULT;
    const isStreaming = body.stream || false;

    try {
      const kbenchPayload = openaiToKbench(body);
      const result = await invokeKbench(kbenchPayload);
      const openaiResp = kbenchToOpenAI(result, model, isStreaming);

      if (openaiResp.error) {
        res.writeHead(500, { "Content-Type": "application/json" });
        res.end(JSON.stringify(openaiResp));
        return;
      }

      if (isStreaming && Array.isArray(openaiResp)) {
        res.writeHead(200, {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        });
        for (const chunk of openaiResp) {
          res.write(`data: ${JSON.stringify(chunk)}\n\n`);
        }
        res.write("data: [DONE]\n\n");
        res.end();
      } else {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(openaiResp));
      }
    } catch (e) {
      console.error("[gateway] OpenAI error:", e.message);
      res.writeHead(502, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          error: { message: e.message, type: "upstream_error", code: null },
        })
      );
    }
    return;
  }

  // Anthropic Messages
  if (req.url?.replace(/\/$/, "").endsWith("/v1/messages")) {
    let body;
    try {
      body = JSON.parse(rawBody.toString());
    } catch {
      res.writeHead(400);
      res.end("Invalid JSON");
      return;
    }

    const model = body.model || LLM_DEFAULT;
    const isStreaming = body.stream || false;

    try {
      const kbenchPayload = anthropicToKbench(body);
      const result = await invokeKbench(kbenchPayload);
      const anthropicResp = kbenchToAnthropic(result, model, isStreaming);

      if (anthropicResp.type === "error") {
        res.writeHead(500, { "Content-Type": "application/json" });
        res.end(JSON.stringify(anthropicResp));
        return;
      }

      if (isStreaming && Array.isArray(anthropicResp)) {
        res.writeHead(200, {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        });
        for (const event of anthropicResp) {
          res.write(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
        }
        res.write("event: message_stop\ndata: {}\n\n");
        res.end();
      } else {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(anthropicResp));
      }
    } catch (e) {
      console.error("[gateway] Anthropic error:", e.message);
      res.writeHead(502, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          type: "error",
          error: { type: "api_error", message: e.message },
        })
      );
    }
    return;
  }

  // Not found
  res.writeHead(404);
  res.end("Not found");
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(
    `[model-gateway] Listening on http://127.0.0.1:${PORT} — model: ${LLM_DEFAULT}`
  );
  console.log(
    `[model-gateway] Endpoints: /v1/chat/completions, /v1/messages, /v1/models`
  );
});
