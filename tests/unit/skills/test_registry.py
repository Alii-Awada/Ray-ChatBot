from __future__ import annotations

import asyncio
from typing import ClassVar

import pytest
from pydantic import BaseModel

from application.skills.registry import (
    SkillExecutionError,
    SkillLoadError,
    SkillRegistry,
)
from domain.skills.contract import SkillContext, SkillResult


class EchoArgs(BaseModel):
    text: str


class Echo:
    name: ClassVar[str] = "echo"
    description: ClassVar[str] = "Echo text back."
    input_schema: ClassVar[type[BaseModel]] = EchoArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, EchoArgs)
        return SkillResult(content=args.text)


class Writer(Echo):
    name: ClassVar[str] = "refund"
    side_effects: ClassVar[bool] = True


class Private(Echo):
    name: ClassVar[str] = "orders"
    requires_auth: ClassVar[bool] = True
    required_scopes: ClassVar[list[str]] = ["orders:read"]


class Slow(Echo):
    name: ClassVar[str] = "slow"

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        await asyncio.sleep(1)
        return SkillResult(content="late")


CTX = SkillContext(tenant_id="t1")


def test_side_effect_skill_refused() -> None:
    with pytest.raises(SkillLoadError, match="side effects"):
        SkillRegistry([Writer()])


def test_duplicate_and_bad_names_refused() -> None:
    with pytest.raises(SkillLoadError, match="duplicate"):
        SkillRegistry([Echo(), Echo()])

    class Bad(Echo):
        name: ClassVar[str] = "Bad Name"

    with pytest.raises(SkillLoadError, match="invalid skill name"):
        SkillRegistry([Bad()])


def test_auth_and_scope_filtering() -> None:
    reg = SkillRegistry([Echo(), Private()])
    enabled = ["echo", "orders"]
    assert [s.name for s in reg.available(enabled=enabled, user_id=None, scopes=[])] == ["echo"]
    assert [s.name for s in reg.available(enabled=enabled, user_id="u1", scopes=[])] == ["echo"]
    names = [s.name for s in reg.available(enabled=enabled, user_id="u1", scopes=["orders:read"])]
    assert names == ["echo", "orders"]
    assert reg.available(enabled=["echo"], user_id=None, scopes=[])[0].name == "echo"


async def test_call_refuses_hidden_skill_even_if_registered() -> None:
    reg = SkillRegistry([Echo(), Private()])
    allowed = reg.available(enabled=["echo", "orders"], user_id=None, scopes=[])
    with pytest.raises(SkillExecutionError, match="not available"):
        await reg.call("orders", {"text": "x"}, CTX, allowed=allowed)


async def test_call_validates_args_and_traces() -> None:
    reg = SkillRegistry([Echo()])
    allowed = reg.available(enabled=["echo"], user_id=None, scopes=[])
    result, trace = await reg.call("echo", {"text": "hi"}, CTX, allowed=allowed)
    assert result.content == "hi"
    assert trace.ok and trace.result_chars == 2 and len(trace.args_hash) == 16
    with pytest.raises(SkillExecutionError, match="invalid arguments"):
        await reg.call("echo", {"wrong": 1}, CTX, allowed=allowed)


async def test_timeout() -> None:
    reg = SkillRegistry([Slow()], timeout_s=0.05)
    allowed = reg.available(enabled=["slow"], user_id=None, scopes=[])
    with pytest.raises(SkillExecutionError, match="timed out"):
        await reg.call("slow", {"text": "x"}, CTX, allowed=allowed)


def test_tool_spec_shape() -> None:
    spec = SkillRegistry.tool_spec(Echo())
    assert spec["type"] == "function"
    assert spec["function"]["name"] == "echo"
    assert spec["function"]["parameters"]["required"] == ["text"]
