"""Skill registry: enforces read-only, auth and scope rules, and traces every call.

Skill registry: enforces read-only, auth and scopes; traces calls.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from domain.skills import Skill, SkillContext, SkillResult

# ---- registry ----------------------------------------------------------------------------------
logger = logging.getLogger("skills.registry")

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class SkillLoadError(RuntimeError):
    """A skill violates the contract and was refused."""


class SkillExecutionError(RuntimeError):
    """A skill call failed; the message is safe to hand to the LLM."""


@dataclass(frozen=True)
class SkillCallTrace:
    tenant_id: str
    skill: str
    args_hash: str
    latency_ms: float
    result_chars: int
    ok: bool
    sensitive: bool


class SkillRegistry:
    def __init__(self, skills: Iterable[Skill] = (), *, timeout_s: float = 10.0) -> None:
        self._skills: dict[str, Skill] = {}
        self._timeout_s = timeout_s
        for skill in skills:
            self.register(skill)

    # ---- loading -----------------------------------------------------------------

    def register(self, skill: Skill) -> None:
        name = getattr(skill, "name", None)
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise SkillLoadError(f"invalid skill name: {name!r}")
        # Read-only is a property of the code, not of the prompt.
        if getattr(skill, "side_effects", True) is not False:
            raise SkillLoadError(f"skill {name!r} declares side effects; refusing to load")
        schema = getattr(skill, "input_schema", None)
        if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
            raise SkillLoadError(f"skill {name!r} input_schema must be a pydantic model")
        if not getattr(skill, "description", "").strip():
            raise SkillLoadError(f"skill {name!r} needs a description")
        if not isinstance(skill, Skill):
            raise SkillLoadError(f"skill {name!r} does not implement the Skill protocol")
        if name in self._skills:
            raise SkillLoadError(f"duplicate skill name {name!r}")
        self._skills[name] = skill

    # ---- selection ---------------------------------------------------------------

    def available(
        self, *, enabled: Iterable[str], user_id: str | None, scopes: Iterable[str]
    ) -> list[Skill]:
        """Skills this session may see. Hidden skills never reach the model."""
        scope_set = set(scopes)
        out: list[Skill] = []
        for name in enabled:
            skill = self._skills.get(name)
            if skill is None:
                continue
            if skill.requires_auth and user_id is None:
                continue
            if not set(skill.required_scopes) <= scope_set:
                continue
            out.append(skill)
        return out

    @staticmethod
    def tool_spec(skill: Skill) -> dict[str, Any]:
        """JSON-schema function definition in the shape Ollama/OpenAI tool calling uses."""
        schema = skill.input_schema.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": skill.name,
                "description": skill.description,
                "parameters": schema,
            },
        }

    # ---- execution ---------------------------------------------------------------

    async def call(
        self,
        name: str,
        raw_args: dict[str, Any],
        ctx: SkillContext,
        *,
        allowed: Iterable[Skill],
    ) -> tuple[SkillResult, SkillCallTrace]:
        """Validate and run a skill the session is allowed to use.

        ``allowed`` is re-checked here: a model asking for a hidden skill is refused
        even if the name exists in the registry.
        """
        skill = next((s for s in allowed if s.name == name), None)
        args_hash = hashlib.sha256(
            json.dumps(raw_args, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        start = time.perf_counter()

        def _trace(ok: bool, result: SkillResult | None) -> SkillCallTrace:
            trace = SkillCallTrace(
                tenant_id=ctx.tenant_id,
                skill=name,
                args_hash=args_hash,
                latency_ms=round((time.perf_counter() - start) * 1000, 2),
                result_chars=len(result.content) if result else 0,
                ok=ok,
                sensitive=bool(result and result.sensitive),
            )
            logger.info("skill_call", extra={"trace": trace.__dict__})
            return trace

        if skill is None:
            _trace(False, None)
            raise SkillExecutionError(f"tool {name!r} is not available in this conversation")
        try:
            args = skill.input_schema.model_validate(raw_args)
        except ValidationError as exc:
            _trace(False, None)
            raise SkillExecutionError(
                f"invalid arguments for {name}: {exc.errors(include_url=False)}"
            ) from exc
        try:
            async with asyncio.timeout(self._timeout_s):
                result = await skill.run(args, ctx)
        except TimeoutError as exc:
            _trace(False, None)
            raise SkillExecutionError(f"{name} timed out") from exc
        except SkillExecutionError:
            _trace(False, None)
            raise
        except Exception as exc:
            _trace(False, None)
            logger.exception("skill_failed", extra={"skill": name, "tenant_id": ctx.tenant_id})
            raise SkillExecutionError(f"{name} failed") from exc
        return result, _trace(True, result)
