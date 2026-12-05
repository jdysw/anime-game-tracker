from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlsplit

from apps.api.game_identity import actual_game_name
from workers.version_evidence import version_number, version_phase


@dataclass(frozen=True)
class VersionCycleRule:
    game: str
    slug: str
    cycle_days: int = 42
    horizon_days: int = 65


CYCLE_RULES: dict[str, VersionCycleRule] = {
    rule.game: rule
    for rule in (
        VersionCycleRule("原神", "genshin", 42),
        VersionCycleRule("崩坏：星穹铁道", "starrail", 42),
        VersionCycleRule("绝区零", "zzz", 42),
        VersionCycleRule("鸣潮", "wuwa", 42),
        VersionCycleRule("重返未来：1999", "re1999", 42),
        VersionCycleRule("白银之城", "silverpalace", 42),
    )
}


def next_minor_version(current: str) -> str | None:
    parts = current.split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return f"{int(parts[0])}.{int(parts[1]) + 1}"


def estimate_cycle_versions(version_rows, existing_previews: list[dict], today: date) -> list[dict]:
    """Generate fallback next-version forecasts from confirmed official version release cadence.

    Only emits an estimate when a configured game has a recent confirmed version event and
    no newer confirmed version event or higher-priority version preview already covers it.
    """
    by_game: dict[str, list[tuple]] = {}
    for row in version_rows:
        event, source, revision, _ = row
        if event.kind != "version" or version_phase(event.title):
            continue
        game = actual_game_name(source, revision) or source.game
        if game not in CYCLE_RULES:
            continue
        if not version_number(event.title):
            continue
        by_game.setdefault(game, []).append(row)

    covered_games = {
        item["game"]
        for item in existing_previews
        if item.get("kind") == "version"
        and (
            item.get("status") in ("official_preview", "forecast")
            or (item.get("starts_on") and str(item["starts_on"]) > today.isoformat())
        )
    }

    estimates: list[dict] = []
    for game, rule in CYCLE_RULES.items():
        if game in covered_games:
            continue
        rows = by_game.get(game)
        if not rows:
            continue
        # If there is already a future confirmed version event, no cycle estimate is needed.
        if any(row[0].starts_on > today for row in rows):
            continue
        latest_row = max(rows, key=lambda row: (row[0].starts_on, row[2].observed_at, row[0].id))
        event, _, revision, announcement = latest_row
        current_ver = version_number(event.title)
        next_ver = next_minor_version(current_ver) if current_ver else None
        if not next_ver:
            continue
        next_day = event.starts_on + timedelta(days=rule.cycle_days)
        if not (today <= next_day <= today + timedelta(days=rule.horizon_days)):
            continue
        url = announcement.public_url(revision.url)
        if urlsplit(url).scheme not in ("http", "https"):
            continue
        estimates.append({
            "id": f"cycle-{rule.slug}-{next_ver.replace('.', '')}",
            "game": game,
            "version": next_ver,
            "kind": "version",
            "phase": "",
            "pool": "",
            "title": f"{next_ver} 版本更新",
            "status": "forecast",
            "estimate": f"按 {rule.cycle_days} 天周期推算（参考 {current_ver} 版本 {event.starts_on.month}月{event.starts_on.day}日）",
            "estimated_on": next_day.isoformat(),
            "announced_on": None,
            "starts_on": None,
            "ends_on": None,
            "starts_at": None,
            "ends_at": None,
            "source": "版本周期推算",
            "url": url,
            "event_id": None,
            "source_checked_at": None,
        })
    return estimates
