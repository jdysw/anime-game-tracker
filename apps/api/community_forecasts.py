import json
import re
import tomllib
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


@dataclass(frozen=True)
class CommunityFeed:
    key: str
    name: str
    game: str
    url: str
    game_slug: str = ""
    tier: str = "L1"
    parser: str = ""
    enabled: bool = True

    @property
    def source(self):
        return {
            "collector": "community_forecasts", "source_key": self.key, "source_name": self.name,
            "game": self.game, "source_url": self.url,
        }


def load_feeds(path=Path(__file__).with_name("forecast_feeds.toml")) -> dict[str, CommunityFeed]:
    with path.open("rb") as file:
        entries = tomllib.load(file).get("feed", [])
    feeds = {}
    for entry in entries:
        feed = CommunityFeed(**entry)
        if feed.enabled:
            feeds[feed.key] = feed
    return feeds


def load_forecast_aliases(path=Path(__file__).with_name("forecast_aliases.toml")) -> dict[str, dict[str, tuple[str, ...]]]:
    with path.open("rb") as file:
        raw = tomllib.load(file)
    result: dict[str, dict[str, tuple[str, ...]]] = {}
    for game_slug, mapping in raw.items():
        if isinstance(mapping, dict):
            result[game_slug] = {
                slug.strip().lower(): tuple(str(alias).strip() for alias in aliases if str(alias).strip())
                for slug, aliases in mapping.items()
                if isinstance(aliases, list) and aliases
            }
    return result


FEEDS = load_feeds()
TAPTAP = FEEDS["community-nte-taptap"]
WUWA_BUILD = FEEDS["community-wuwa-build"]
SNAPSHOT_ID = "community-forecast-snapshot"


def make_candidate_key(source_key: str, version: str, phase: str, raw_slug: str) -> str:
    phase_slug = "p1" if phase in ("上半", "第一期") else "p2" if phase in ("下半", "第二期") else (phase or "ver")
    clean_slug = re.sub(r"[^a-z0-9\u4e00-\u9fff_-]+", "-", raw_slug.strip().lower()).strip("-") or "item"
    return f"{source_key}:{version}:{phase_slug}:{clean_slug}"


def make_forecast_id(game_slug: str, version: str, kind: str, phase: str, raw_slug: str) -> str:
    ver_compact = version.replace(".", "")
    if kind == "version":
        return f"version-{game_slug}-{ver_compact}"
    clean_slug = re.sub(r"[^a-z0-9\u4e00-\u9fff_-]+", "-", raw_slug.strip().lower()).strip("-")
    if not clean_slug:
        clean_slug = "p1" if phase in ("上半", "第一期") else "p2"
    return f"{game_slug}-{ver_compact}-{clean_slug}"


def _validate_rows(rows: list[dict], *, require_aliases: bool = True) -> list[dict]:
    keys = set()
    for row in rows:
        key = (row["id"], row["version"], row["phase"], row["kind"])
        if key in keys:
            raise ValueError("社区预测项目重复")
        keys.add(key)
        if row["kind"] not in {"banner", "version"} or not row["evidence"].strip():
            raise ValueError("社区预测快照缺少类别或证据")
        if require_aliases and not row.get("aliases"):
            raise ValueError("社区预测快照缺少类别或证据")
        if row.get("estimated_on"):
            date.fromisoformat(row["estimated_on"])
    return rows


def read_forecast_snapshot_full(body: str) -> tuple[list[dict], list[dict]]:
    data = json.loads(body)
    if data.get("format") != 1 or not isinstance(data.get("rows"), list):
        raise ValueError("社区预测快照格式无效")
    rows = _validate_rows(data["rows"], require_aliases=True)
    pending = data.get("pending_rows", [])
    if not isinstance(pending, list):
        raise ValueError("社区预测待审列表格式无效")
    pending_rows = _validate_rows(pending, require_aliases=False)
    return rows, pending_rows


def read_forecast_snapshot(body: str) -> list[dict]:
    rows, _ = read_forecast_snapshot_full(body)
    return rows


def date_window(day: str):
    anchor = date.fromisoformat(day)
    return (anchor - timedelta(days=8)).isoformat(), (anchor + timedelta(days=28)).isoformat()
