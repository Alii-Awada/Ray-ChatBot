"""Keep graphify-out/ current while Claude edits the project.

mark     PostToolUse (Edit/Write): flag the graph as stale when a project file changed.
refresh  Stop: if flagged, run `graphify update .` once (AST only, no tokens), then clear it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKER = ROOT / "graphify-out" / ".claude_needs_update"
SKIP = {"graphify-out", ".claude", ".venv", "node_modules", "dist", ".git"}


def mark() -> None:
    try:
        payload = json.load(sys.stdin)
        path = Path(payload.get("tool_input", {}).get("file_path", "")).resolve()
        rel = path.relative_to(ROOT)
    except (ValueError, OSError, json.JSONDecodeError):
        return  # not a project file
    if SKIP.isdisjoint(rel.parts) and MARKER.parent.is_dir():
        MARKER.touch()


def refresh() -> None:
    if not MARKER.exists():
        return
    exe = shutil.which("graphify") or str(Path.home() / ".local" / "bin" / "graphify.exe")
    result = subprocess.run(  # noqa: S603 - fixed command, no user input
        [exe, "update", "."], cwd=ROOT, capture_output=True, text=True, timeout=110, check=False
    )
    if result.returncode == 0:
        MARKER.unlink(missing_ok=True)
    else:
        print(f"graphify update failed: {result.stderr[-500:]}", file=sys.stderr)


if __name__ == "__main__":
    {"mark": mark, "refresh": refresh}[sys.argv[1]]()
