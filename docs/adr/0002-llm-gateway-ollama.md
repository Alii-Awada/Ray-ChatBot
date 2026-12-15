# ADR-0002: Thin LLM gateway with Ollama as the core provider

Status: accepted (Phase 1) · Date: 2026-11-17

## Context
The blueprint calls for a thin internal gateway (tiering, fallback, token accounting)
over two providers. The product owner chose Ollama as the core LLM runtime.

## Decision
- The `llm` context (`chatbot/{domain,application,infrastructure}/llm`) (originally `packages/llm-gateway`, see ADR-0004) defines provider-neutral types (`ChatMessage`, `StreamEvent`,
  `ToolCall`) and a `ChatProvider` protocol. `OllamaClient` is the only implementation and
  talks to Ollama's native `/api/chat` (NDJSON streaming, `tools`) and `/api/embed`.
- `LLMGateway` maps manifest tiers (`small`/`standard`/`large`) to ordered routes
  `(provider, model)`. It falls back to the next route only on connection/5xx errors that
  happen **before** any token was produced; mid-stream failures surface as errors.
  It enforces a hard output-token cap over whatever the manifest asks for and reports
  usage (prompt/completion tokens) per tenant through a hook.
- The gateway lives in a shared package (not inside `chat-api/app/llm` as the blueprint
  sketched) because the ingestion worker needs the same embedding client.
- Defaults (all configurable by env):
  - Chat: `qwen3:8b` — reliable tool calling in Ollama, strong French, fits a 12–16 GB GPU.
    Sent with `think: false` to keep time-to-first-token low.
  - Embeddings: `bge-m3` (1024-d, multilingual EN/FR).

## Consequences
- Adding a hosted provider later (Anthropic, OpenAI, Gemini) means one new class
  implementing `stream_chat`; tiers can mix providers.
- Self-hosting moves cost from tokens to GPUs: capacity planning (concurrent streams per
  GPU, `OLLAMA_NUM_PARALLEL`) becomes part of the latency SLO (p95 TTFT < 2 s).
- Model choice is provisional until the Phase 1 bake-off on the golden set
  (candidates: `qwen3:8b`, `llama3.1:8b`, `mistral-small3.2`; embeddings `bge-m3` vs
  `nomic-embed-text`/`multilingual-e5`).
