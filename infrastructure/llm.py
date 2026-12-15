"""Ollama provider: streaming chat with tool calling, and embeddings.

Uses Ollama's native REST API:
  POST /api/chat   (NDJSON stream; tool calls arrive in ``message.tool_calls``)
  POST /api/embed  (batched embeddings)

Ollama chat and embedding adapters.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from domain.llm import (
    ChatMessage,
    ChatOptions,
    ProviderResponseError,
    ProviderUnavailableError,
    StreamEvent,
    ToolCall,
    Usage,
)

# ---- ollama ------------------------------------------------------------------------------------
logger = logging.getLogger("llm.ollama")


class _RetryableStart(Exception):
    """A chat call failed before Ollama returned any output."""


def _to_ollama_message(msg: ChatMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": msg.role, "content": msg.content}
    if msg.tool_calls:
        out["tool_calls"] = [
            {"function": {"name": c.name, "arguments": c.arguments}} for c in msg.tool_calls
        ]
    if msg.role == "tool" and msg.tool_name:
        out["tool_name"] = msg.tool_name
    return out


def _parse_tool_calls(raw: list[dict[str, Any]] | None) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for item in raw or []:
        fn = item.get("function") or {}
        name = fn.get("name")
        if not isinstance(name, str):
            continue
        args = fn.get("arguments") or {}
        if isinstance(args, str):  # some models return a JSON string
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        calls.append(ToolCall(name=name, arguments=args, id=item.get("id")))
    return calls


_TOOL_CALL_TAG = "<tool_call>"
_TEXT_CALL_RE = re.compile(r"^([a-z][a-z0-9_]*)\s*\(?\s*(\{.*\})\s*\)?$", re.S)


def _unwrap_tool_call_tags(text: str) -> str:
    s = text.strip()
    if s.startswith(_TOOL_CALL_TAG):
        s = s[len(_TOOL_CALL_TAG) :]
    return s.removesuffix("</tool_call>").strip()


def _may_be_text_tool_call(prefix: str, tool_names: set[str]) -> bool:
    """Could ``prefix`` (the reply so far) still turn out to be a tool call typed as text?"""
    s = prefix.lstrip()
    if not s:
        return True
    if _TOOL_CALL_TAG.startswith(s) or s.startswith((_TOOL_CALL_TAG, "{")):
        return True
    for name in tool_names:
        if name.startswith(s):
            return True
        if s.startswith(name):
            rest = s[len(name) :]
            if not rest or rest[0] in " \t\n({":
                return True
    return False


def _parse_text_tool_call(text: str, tool_names: set[str]) -> ToolCall | None:
    """Recover a tool call that a small model wrote as plain text instead of a structured call.

    Accepts ``name {json}``, ``name({json})`` and ``{"name": ..., "arguments": {...}}``,
    optionally inside <tool_call> tags, and only for tools offered in this request.
    """
    s = _unwrap_tool_call_tags(text)
    name: object = None
    args: object = None
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return None
        if isinstance(obj, dict):
            name, args = obj.get("name"), obj.get("arguments", obj.get("parameters", {}))
    else:
        m = _TEXT_CALL_RE.match(s)
        if m:
            try:
                name, args = m.group(1), json.loads(m.group(2))
            except json.JSONDecodeError:
                return None
    if isinstance(name, str) and name in tool_names and isinstance(args, dict):
        return ToolCall(name=name, arguments=args)
    return None


class OllamaClient:
    """Thin async client; one instance per process, shared httpx connection pool."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = 120.0,
        connect_timeout_s: float = 5.0,
        keep_alive: str | None = "30m",
        think: bool | None = False,
        retries: int = 2,
        retry_delay_s: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout_s, connect=connect_timeout_s),
            transport=transport,
        )
        self._keep_alive = keep_alive
        self._think = think
        # Ollama answers 5xx when loading a model fails, e.g. a llama-server crash during
        # GPU initialisation; the next load usually succeeds. Retried only before any output.
        self._retries = max(0, retries)
        self._retry_delay_s = retry_delay_s

    async def _backoff(self, attempt: int, what: str, error: str) -> bool:
        """Sleep before retry number ``attempt + 1``; False when retries are used up."""
        if attempt >= self._retries:
            return False
        logger.warning("ollama_retry", extra={"call": what, "attempt": attempt + 1, "error": error})
        await asyncio.sleep(self._retry_delay_s * (attempt + 1))
        return True

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self, timeout_s: float = 2.0) -> bool:
        """Readiness probe: is the Ollama server answering? (Not whether a model is loaded.)"""
        try:
            resp = await self._client.get("/api/version", timeout=timeout_s)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def embed(self, model: str, inputs: list[str]) -> list[list[float]]:
        attempt = 0
        while True:
            try:
                resp = await self._client.post(
                    "/api/embed", json={"model": model, "input": inputs, "truncate": True}
                )
            except httpx.HTTPError as exc:
                if await self._backoff(attempt, "embed", str(exc)):
                    attempt += 1
                    continue
                raise ProviderUnavailableError(f"ollama embed failed: {exc}") from exc
            if resp.status_code < 500:
                break
            if not await self._backoff(attempt, "embed", f"HTTP {resp.status_code}"):
                raise ProviderUnavailableError(f"ollama embed {resp.status_code}")
            attempt += 1
        if resp.status_code >= 400:
            raise ProviderResponseError(f"ollama embed {resp.status_code}: {resp.text[:300]}")
        try:
            payload = resp.json()
        except ValueError:  # json.JSONDecodeError, e.g. an HTML page from a proxy
            payload = None
        vectors = payload.get("embeddings") if isinstance(payload, dict) else None
        if not isinstance(vectors, list):
            raise ProviderResponseError("ollama embed returned an unexpected payload")
        return [[float(x) for x in v] for v in vectors]

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        options: ChatOptions,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        payload: dict[str, Any] = {
            "model": options.model,
            "messages": [_to_ollama_message(m) for m in messages],
            "stream": True,
            "options": {
                "temperature": options.temperature,
                "num_predict": options.max_output_tokens,
            },
        }
        if tools:
            payload["tools"] = tools
        if self._keep_alive is not None:
            payload["keep_alive"] = self._keep_alive
        if self._think is not None:
            payload["think"] = self._think

        tool_names = {
            str(t.get("function", {}).get("name")) for t in tools or [] if isinstance(t, dict)
        }
        attempt = 0
        while True:
            try:
                async for event in self._stream_once(payload, options, tool_names):
                    yield event
                return
            except _RetryableStart as exc:
                if not await self._backoff(attempt, "chat", str(exc)):
                    raise ProviderUnavailableError(str(exc)) from exc
                attempt += 1

    async def _stream_once(
        self, payload: dict[str, Any], options: ChatOptions, tool_names: set[str]
    ) -> AsyncIterator[StreamEvent]:
        """One /api/chat call. Failures before the response starts raise _RetryableStart.

        When tools are offered, the start of the reply is held back while it could still be a
        tool call typed as text (see _parse_text_tool_call); normal answers are released as
        soon as they can't be one, usually at the first token.
        """
        pending_calls: list[ToolCall] = []
        held: list[str] | None = [] if tool_names else None
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code >= 500:
                    body = (await resp.aread()).decode(errors="replace")[:300]
                    raise _RetryableStart(f"ollama {resp.status_code}: {body}")
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")[:300]
                    raise ProviderResponseError(f"ollama {resp.status_code}: {body}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise ProviderResponseError(
                            f"bad NDJSON from ollama: {line[:120]}"
                        ) from exc
                    if "error" in chunk:
                        raise ProviderResponseError(f"ollama error: {chunk['error']}")
                    message = chunk.get("message") or {}
                    text = message.get("content") or ""
                    if text and held is not None:
                        held.append(text)
                        if not _may_be_text_tool_call("".join(held), tool_names):
                            yield StreamEvent(kind="token", text="".join(held))
                            held = None
                    elif text:
                        yield StreamEvent(kind="token", text=text)
                    pending_calls.extend(_parse_tool_calls(message.get("tool_calls")))
                    if chunk.get("done"):
                        if held:
                            recovered = _parse_text_tool_call("".join(held), tool_names)
                            if recovered is not None and not pending_calls:
                                logger.info("ollama_text_tool_call", extra={"tool": recovered.name})
                                pending_calls.append(recovered)
                            else:
                                yield StreamEvent(kind="token", text="".join(held))
                        if pending_calls:
                            yield StreamEvent(kind="tool_calls", tool_calls=pending_calls)
                        yield StreamEvent(
                            kind="done",
                            usage=Usage(
                                prompt_tokens=int(chunk.get("prompt_eval_count") or 0),
                                completion_tokens=int(chunk.get("eval_count") or 0),
                                model=options.model,
                                provider=self.name,
                            ),
                        )
                        return
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # Nothing was sent back yet, so trying again cannot duplicate output.
            raise _RetryableStart(f"ollama unreachable: {exc}") from exc
        except httpx.RemoteProtocolError as exc:
            raise ProviderUnavailableError(f"ollama unreachable: {exc}") from exc
        except httpx.ReadTimeout as exc:
            raise ProviderUnavailableError("ollama read timeout") from exc
        except httpx.HTTPError as exc:
            # Any other transport failure (reset connection, pool timeout...). The gateway
            # falls back to the next route only if nothing was streamed yet.
            raise ProviderUnavailableError(f"ollama transport error: {exc!r}") from exc
        raise ProviderResponseError("ollama stream ended without done=true")


class OllamaEmbedder:
    name = "ollama"

    def __init__(self, client: OllamaClient, model: str, *, batch_size: int = 32) -> None:
        self._client = client
        self.model = model
        self._batch_size = batch_size

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors = await self._client.embed(self.model, batch)
            if len(vectors) != len(batch):
                raise ProviderResponseError("ollama embed returned the wrong number of vectors")
            out.extend(vectors)
        return out
