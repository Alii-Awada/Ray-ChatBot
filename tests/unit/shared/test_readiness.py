from __future__ import annotations

from application.shared.health import CheckReadiness


async def test_readiness_reports_each_probe_and_treats_errors_as_down() -> None:
    async def up() -> bool:
        return True

    async def down() -> bool:
        return False

    async def broken() -> bool:
        raise ConnectionError("refused")

    checks = await CheckReadiness({"db": up, "llm": down, "cache": broken}).execute()
    assert checks == {"db": True, "llm": False, "cache": False}
