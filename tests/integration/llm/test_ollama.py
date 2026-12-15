from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from application.llm.gateway import LLMGateway, Route
from domain.llm.types import (
    ChatMessage,
    ChatOptions,
    ProviderResponseError,
    ProviderUnavailableError,
    StreamEvent,
    ToolCall,
    Usage,
)
from infrastructure.llm.ollama import OllamaClient, OllamaEmbedder


def ndjson(*chunks: dict[str, Any]) -> bytes:
    return b"".join(json.dumps(c).encode() + b"\n" for c in chunks)


def make_client(handler: Any, *, retries: int = 2) -> OllamaClient:
    return OllamaClient(
        "http://ollama.test",
        retries=retries,
        retry_delay_s=0.0,
        transport=httpx.MockTransport(handler),
    )


DONE = {"message": {"role": "assistant", "content": ""}, "done": True}


def flaky(fail_times: int, ok: httpx.Response) -> tuple[Any, list[int]]:
    """Handler that answers 500 (like a crashed model load) ``fail_times`` times, then ``ok``."""
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) <= fail_times:
            return httpx.Response(500, text="llama-server process has terminated")
        return ok

    return handler, calls


async def test_chat_retries_a_failed_model_load() -> None:
    ok = httpx.Response(200, content=ndjson({"message": {"content": "hi"}, "done": False}, DONE))
    handler, calls = flaky(2, ok)
    events = await collect(make_client(handler).stream_chat([], ChatOptions(model="m")))
    assert [e.text for e in events if e.kind == "token"] == ["hi"]
    assert len(calls) == 3


async def test_chat_gives_up_after_retries() -> None:
    handler, calls = flaky(99, httpx.Response(200))
    with pytest.raises(ProviderUnavailableError, match="500"):
        await collect(make_client(handler, retries=1).stream_chat([], ChatOptions(model="m")))
    assert len(calls) == 2


async def test_chat_does_not_retry_after_output_started() -> None:
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=ndjson({"message": {"content": "par"}, "done": False}))

    with pytest.raises(ProviderResponseError, match="without done"):
        await collect(make_client(handler).stream_chat([], ChatOptions(model="m")))
    assert len(calls) == 1


async def test_client_errors_are_not_retried() -> None:
    handler, calls = flaky(0, httpx.Response(404, text="model not found"))
    with pytest.raises(ProviderResponseError):
        await make_client(handler).embed("m", ["x"])
    assert len(calls) == 1


SEARCH_TOOL = [{"type": "function", "function": {"name": "site_search", "parameters": {}}}]


def text_reply(*pieces: str) -> Any:
    chunks = [{"message": {"content": p}, "done": False} for p in pieces]
    return lambda req: httpx.Response(200, content=ndjson(*chunks, DONE))


@pytest.mark.parametrize(
    "pieces",
    [
        ('site_search {"query": "returns policy"}',),
        ("site", '_search {"query":', ' "returns policy"}'),  # split across chunks
        ('site_search({"query": "returns policy"})',),
        ('<tool_call>\n{"name": "site_search", "arguments": {"query": "returns policy"}}\n',),
        ('{"name": "site_search", "arguments": {"query": "returns policy"}}',),
    ],
)
async def test_tool_call_typed_as_text_is_recovered(pieces: tuple[str, ...]) -> None:
    events = await collect(
        make_client(text_reply(*pieces)).stream_chat([], ChatOptions(model="m"), SEARCH_TOOL)
    )
    assert [e.kind for e in events] == ["tool_calls", "done"]
    assert events[0].tool_calls == [
        ToolCall(name="site_search", arguments={"query": "returns policy"})
    ]


async def test_plain_answers_stream_immediately_when_tools_are_offered() -> None:
    events = await collect(
        make_client(text_reply("Our", " returns", " take 30 days [1].")).stream_chat(
            [], ChatOptions(model="m"), SEARCH_TOOL
        )
    )
    assert [e.text for e in events if e.kind == "token"] == [
        "Our",
        " returns",
        " take 30 days [1].",
    ]


@pytest.mark.parametrize(
    "pieces",
    [
        ("site_search", " is not available"),  # starts like a tool name, then prose
        ('unknown_tool {"q": 1}',),  # not an offered tool
        ('{"note": "just json"}',),
    ],
)
async def test_text_that_is_not_a_tool_call_is_kept(pieces: tuple[str, ...]) -> None:
    events = await collect(
        make_client(text_reply(*pieces)).stream_chat([], ChatOptions(model="m"), SEARCH_TOOL)
    )
    assert "".join(e.text for e in events if e.kind == "token") == "".join(pieces)
    assert not any(e.kind == "tool_calls" for e in events)


async def test_text_is_not_parsed_as_a_tool_call_when_no_tools_are_offered() -> None:
    events = await collect(
        make_client(text_reply('site_search {"query": "x"}')).stream_chat(
            [], ChatOptions(model="m")
        )
    )
    assert [e.kind for e in events] == ["token", "done"]


async def test_embed_retries_a_failed_model_load() -> None:
    handler, calls = flaky(1, httpx.Response(200, json={"embeddings": [[0.5, 0.25]]}))
    assert await make_client(handler).embed("m", ["x"]) == [[0.5, 0.25]]
    assert len(calls) == 2


async def test_embed_gives_up_after_retries() -> None:
    handler, calls = flaky(99, httpx.Response(200))
    with pytest.raises(ProviderUnavailableError, match="500"):
        await make_client(handler, retries=2).embed("m", ["x"])
    assert len(calls) == 3


async def collect(it: AsyncIterator[StreamEvent]) -> list[StreamEvent]:
    return [e async for e in it]


async def test_stream_tokens_and_usage() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        body = ndjson(
            {"message": {"role": "assistant", "content": "Hel"}, "done": False},
            {"message": {"role": "assistant", "content": "lo"}, "done": False},
            {
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "prompt_eval_count": 11,
                "eval_count": 2,
            },
        )
        return httpx.Response(200, content=body)

    client = make_client(handler)
    events = await collect(
        client.stream_chat(
            [ChatMessage(role="user", content="hi")],
            ChatOptions(model="m", temperature=0.1, max_output_tokens=50),
        )
    )
    assert "".join(e.text for e in events if e.kind == "token") == "Hello"
    assert events[-1].kind == "done"
    assert events[-1].usage == Usage(
        prompt_tokens=11, completion_tokens=2, model="m", provider="ollama"
    )
    assert seen["options"] == {"temperature": 0.1, "num_predict": 50}
    assert seen["think"] is False and seen["stream"] is True and "tools" not in seen


async def test_tool_calls_parsed_including_string_arguments() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        payload = json.loads(req.content)
        assert payload["tools"][0]["function"]["name"] == "site_search"
        # tool message round-trip shape
        assert payload["messages"][1]["tool_calls"][0]["function"]["name"] == "site_search"
        assert payload["messages"][2]["tool_name"] == "site_search"
        return httpx.Response(
            200,
            content=ndjson(
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "site_search",
                                    "arguments": {"query": "returns"},
                                }
                            },
                            {"function": {"name": "handoff", "arguments": '{"reason": "x"}'}},
                        ],
                    },
                    "done": False,
                },
                {"message": {"role": "assistant", "content": ""}, "done": True},
            ),
        )

    client = make_client(handler)
    msgs = [
        ChatMessage(role="user", content="q"),
        ChatMessage(role="assistant", tool_calls=[ToolCall(name="site_search", arguments={})]),
        ChatMessage(role="tool", tool_name="site_search", content="r"),
    ]
    tools = [{"type": "function", "function": {"name": "site_search", "parameters": {}}}]
    events = await collect(client.stream_chat(msgs, ChatOptions(model="m"), tools))
    calls = next(e for e in events if e.kind == "tool_calls").tool_calls
    assert [(c.name, c.arguments) for c in calls] == [
        ("site_search", {"query": "returns"}),
        ("handoff", {"reason": "x"}),
    ]


async def test_errors_are_classified() -> None:
    client = make_client(lambda req: httpx.Response(503, text="loading"))
    with pytest.raises(ProviderUnavailableError):
        await collect(client.stream_chat([], ChatOptions(model="m")))
    client = make_client(lambda req: httpx.Response(404, text="model not found"))
    with pytest.raises(ProviderResponseError, match="model not found"):
        await collect(client.stream_chat([], ChatOptions(model="m")))

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderUnavailableError):
        await collect(make_client(boom).stream_chat([], ChatOptions(model="m")))
    client = make_client(lambda req: httpx.Response(200, content=ndjson({"error": "oom"})))
    with pytest.raises(ProviderResponseError, match="oom"):
        await collect(client.stream_chat([], ChatOptions(model="m")))


async def test_embedder_batches() -> None:
    sizes: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        payload = json.loads(req.content)
        sizes.append(len(payload["input"]))
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2]] * len(payload["input"])})

    emb = OllamaEmbedder(make_client(handler), "bge-m3", batch_size=2)
    out = await emb.embed(["a", "b", "c"])
    assert sizes == [2, 1] and len(out) == 3


class StubProvider:
    name = "fake"

    def __init__(self, fail_with: Exception | None = None, fail_after_token: bool = False) -> None:
        self.fail_with = fail_with
        self.fail_after_token = fail_after_token
        self.calls: list[ChatOptions] = []

    async def stream_chat(
        self, messages: list[ChatMessage], options: ChatOptions, tools: Any = None
    ) -> AsyncIterator[StreamEvent]:
        self.calls.append(options)
        if self.fail_with and not self.fail_after_token:
            raise self.fail_with
        yield StreamEvent(kind="token", text=options.model)
        if self.fail_with:
            raise self.fail_with
        yield StreamEvent(kind="done", usage=Usage(completion_tokens=1, model=options.model))


async def test_gateway_falls_back_before_output_and_caps_tokens() -> None:
    bad = StubProvider(fail_with=ProviderUnavailableError("down"))
    good = StubProvider()
    usage: list[tuple[str, Usage]] = []
    gw = LLMGateway(
        {"standard": [Route(bad, "primary"), Route(good, "backup")]},
        hard_max_output_tokens=100,
        on_usage=lambda t, u: usage.append((t, u)),
    )
    events = await collect(
        gw.stream_chat([], tier="standard", temperature=0, max_output_tokens=999, tenant_id="t1")
    )
    assert [e.text for e in events if e.kind == "token"] == ["backup"]
    assert good.calls[0].max_output_tokens == 100
    assert usage[0][0] == "t1"


async def test_gateway_does_not_fall_back_mid_stream() -> None:
    flaky = StubProvider(fail_with=ProviderUnavailableError("cut"), fail_after_token=True)
    good = StubProvider()
    gw = LLMGateway({"standard": [Route(flaky, "a"), Route(good, "b")]})
    with pytest.raises(ProviderUnavailableError):
        await collect(gw.stream_chat([], tier="standard", temperature=0, max_output_tokens=10))
    assert good.calls == []


async def test_unknown_tier_uses_standard() -> None:
    p = StubProvider()
    gw = LLMGateway({"standard": [Route(p, "std")]})
    events = await collect(gw.stream_chat([], tier="large", temperature=0, max_output_tokens=10))
    assert events[0].text == "std"


@pytest.mark.parametrize(
    "error", [httpx.ReadError("reset"), httpx.WriteError("broken pipe"), httpx.PoolTimeout("pool")]
)
async def test_any_transport_error_lets_the_gateway_fall_back(error: httpx.HTTPError) -> None:
    def broken(req: httpx.Request) -> httpx.Response:
        raise error

    ollama = make_client(broken)
    with pytest.raises(ProviderUnavailableError):
        await collect(ollama.stream_chat([], ChatOptions(model="m")))
    backup = StubProvider()
    gw = LLMGateway({"standard": [Route(ollama, "primary"), Route(backup, "backup")]})
    events = await collect(gw.stream_chat([], tier="standard", temperature=0, max_output_tokens=9))
    assert [e.text for e in events if e.kind == "token"] == ["backup"]


async def test_embed_rejects_a_body_that_is_not_json() -> None:
    client = make_client(lambda req: httpx.Response(200, text="<html>proxy error</html>"))
    with pytest.raises(ProviderResponseError, match="unexpected payload"):
        await client.embed("bge-m3", ["a"])
    client = make_client(lambda req: httpx.Response(200, json=["not", "an", "object"]))
    with pytest.raises(ProviderResponseError, match="unexpected payload"):
        await client.embed("bge-m3", ["a"])


@pytest.mark.ollama
@pytest.mark.skipif(os.environ.get("RUN_OLLAMA_TESTS") != "1", reason="needs a live Ollama")
async def test_live_ollama_tool_call() -> None:  # pragma: no cover - manual/live
    client = OllamaClient(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))
    model = os.environ.get("OLLAMA_CHAT_MODEL", "qwen3:8b")
    tools = [
        {
            "type": "function",
            "function": {
                "name": "site_search",
                "description": "Search the website",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            },
        }
    ]
    events = await collect(
        client.stream_chat(
            [
                ChatMessage(role="system", content="Always call site_search before answering."),
                ChatMessage(role="user", content="What is your returns policy?"),
            ],
            ChatOptions(model=model),
            tools,
        )
    )
    assert any(e.kind == "tool_calls" for e in events)
    await client.aclose()
