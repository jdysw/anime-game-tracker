"""Sync read-only upstream gacha-calendar-core files into workers/vendor/gacha_calendar_core.

Run `uv run python scripts/sync_gacha_core.py` whenever EastMG/dsh-gacha-calendar
releases updated parsers or game adapters.
"""

from pathlib import Path
import json
import httpx

UPSTREAM_BASE = "https://raw.githubusercontent.com/EastMG/dsh-gacha-calendar/main/packages/core"
TARGET_DIR = Path(__file__).resolve().parent.parent / "workers" / "vendor" / "gacha_calendar_core"


def sync() -> str:
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "anime-game-tracker/gacha-core-sync"}
    with httpx.Client(timeout=30.0, headers=headers, follow_redirects=True) as client:
        for name in ("package.json", "core.mjs"):
            resp = client.get(f"{UPSTREAM_BASE}/{name}")
            resp.raise_for_status()
            (TARGET_DIR / name).write_bytes(resp.content)
    pkg = json.loads((TARGET_DIR / "package.json").read_text(encoding="utf-8"))
    version = pkg.get("version", "unknown")
    print(f"Synced gacha-calendar-core v{version} -> {TARGET_DIR}")
    return version


if __name__ == "__main__":
    sync()
