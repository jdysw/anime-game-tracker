from dataclasses import dataclass
from datetime import date, timedelta
import re
from urllib.parse import urlsplit

from apps.api.game_identity import actual_game_name
from apps.api.game_registry import GAME_SPECS
from apps.api.version_evidence import version_number, version_phase

MAINTENANCE_VERSION_RE = re.compile(r"闪断更新|不停服更新|停服维护|版本更新停机维护|停机维护|热更")


def is_major_version_event(event, game_name: str | None = None) -> bool:
    if event.kind != "version" or version_phase(event.title):
        return False
    if MAINTENANCE_VERSION_RE.search(event.title):
        return False
    if version_number(event.title):
        return True
    if event.ends_on and event.ends_on > event.starts_on:
        return True
    if "「" in event.title and ("版本" in event.title or "SideStory" in event.title or "故事集" in event.title):
        return True
    return False


def resolve_version_end(
    event,
    game_name: str,
    *,
    same_game_major_starts: list[date],
    same_game_activities: list[tuple[date, date | None]],
    next_preview_days: list[date],
) -> tuple[date | None, bool]:
    """Return (version_ends_on, is_estimated) for a major version event."""
    if not is_major_version_event(event, game_name):
        return None, False
    if event.ends_on and event.ends_on > event.starts_on:
        return event.ends_on, False

    later_versions = [day for day in same_game_major_starts if day > event.starts_on]
    if later_versions:
        next_start = min(later_versions)
        return max(event.starts_on, next_start - timedelta(days=1)), False

    later_previews = [
        day for day in next_preview_days
        if event.starts_on < day <= event.starts_on + timedelta(days=120)
    ]
    if later_previews:
        next_day = min(later_previews)
        return max(event.starts_on, next_day - timedelta(days=1)), False

    act_ends = [
        end_on for start_on, end_on in same_game_activities
        if end_on is not None
        and event.starts_on <= start_on <= event.starts_on + timedelta(days=65)
        and event.starts_on < end_on <= event.starts_on + timedelta(days=110)
    ]
    if act_ends:
        return max(act_ends), False

    rule = CYCLE_RULES.get(game_name)
    if rule:
        return event.starts_on + timedelta(days=rule.cycle_days - 1), True
    return None, False


def estimate_preview_version_end(game_name: str, start_iso: str | None) -> tuple[str | None, bool]:
    if not start_iso:
        return None, False
    rule = CYCLE_RULES.get(game_name)
    if not rule:
        return None, False
    try:
        start_day = date.fromisoformat(start_iso)
    except ValueError:
        return None, False
    return (start_day + timedelta(days=rule.cycle_days - 1)).isoformat(), True


@dataclass(frozen=True)
class VersionCycleRule:
    game: str
    slug: str
    cycle_days: int = 42
    horizon_days: int = 65


CYCLE_RULES: dict[str, VersionCycleRule] = {
    spec.name: VersionCycleRule(
        game=spec.name,
        slug=spec.slug,
        cycle_days=spec.version_cycle_days,
        horizon_days=spec.version_horizon_days,
    )
    for spec in GAME_SPECS
    if spec.version_cycle_days is not None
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
            "pool_type": None,
            "title": f"{next_ver} 版本",
            "status": "forecast",
            "estimate": f"按 {rule.cycle_days} 天周期推算（参考 {current_ver} 版本 {event.starts_on.month}月{event.starts_on.day}日）",
            "estimated_on": next_day.isoformat(),
            "announced_on": None,
            "starts_on": None,
            "ends_on": None,
            "starts_at": None,
            "ends_at": None,
            "version_ends_on": (next_day + timedelta(days=rule.cycle_days - 1)).isoformat(),
            "version_ends_estimated": True,
            "source": "版本周期推算",
            "url": url,
            "event_id": None,
            "source_checked_at": None,
        })
    return estimates
