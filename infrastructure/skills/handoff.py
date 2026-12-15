"""handoff: return the tenant's human support channels."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, Field

from domain.skills.contract import Citation, SkillContext, SkillResult, cite


class HandoffArgs(BaseModel):
    reason: str = Field(
        default="",
        max_length=200,
        description="Short reason, e.g. 'user asked for a human' or 'no answer found'.",
    )


class HandoffSkill:
    name: ClassVar[str] = "handoff"
    description: ClassVar[str] = (
        "Get the ways to reach human support (email, contact page, ticket form). Use it when "
        "the user asks for a person, when you cannot find the answer, or for account-specific "
        "problems you cannot see."
    )
    input_schema: ClassVar[type[BaseModel]] = HandoffArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        channels = ctx.config.get("channels") or {}
        lines: list[str] = []
        citations: list[Citation] = []
        if channels.get("url"):
            citations.append(Citation(title="Contact support", url=str(channels["url"])))
            lines.append(f"- Contact page: {channels['url']} {cite(len(citations) - 1)}")
        if channels.get("ticket_url"):
            citations.append(
                Citation(title="Open a support ticket", url=str(channels["ticket_url"]))
            )
            lines.append(
                f"- Support ticket form: {channels['ticket_url']} {cite(len(citations) - 1)}"
            )
        if channels.get("email"):
            lines.append(f"- Email: {channels['email']}")
        if not lines:
            return SkillResult(content="No human support channel is configured for this site.")
        return SkillResult(
            content="Human support options:\n" + "\n".join(lines), citations=citations
        )
