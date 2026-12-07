import re
import tomllib
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from apps.api.calendar_visibility import activity_type
from apps.api.community_forecasts import (
    FEEDS,
    date_window,
    make_candidate_key,
    read_forecast_snapshot_full,
)
from apps.api.game_identity import actual_game_name
from apps.api.title_normalization import normalize_event_title
from workers.version_evidence import version_number, version_phase


@dataclass(frozen=True)
class SchedulePreview:
    id: str
    game: str
    version: str
    title: str
    aliases: tuple[str, ...]
    earliest: str
    latest: str
    source: str
    url: str
    kind: str = "banner"
    phase: str = ""
    pool: str = ""
    estimate: str | None = None
    estimated_on: str | None = None
    announced_on: str | None = None
    official: bool = False
    community_feed: str | None = None
    source_checked_at: str | None = None


def load_catalog(path=Path(__file__).with_name("banner_preview_catalog.toml")):
    with path.open("rb") as file:
        rows = tuple(SchedulePreview(**entry) for entry in tomllib.load(file)["preview"])
    if len({row.id for row in rows}) != len(rows):
        raise ValueError("卡池预告 ID 重复")
    for row in rows:
        earliest, latest = map(date.fromisoformat, (row.earliest, row.latest))
        parsed_url = urlsplit(row.url)
        if (latest < earliest or row.game not in OFFICIAL_SOURCES or row.kind not in {"banner", "version"}
                or (row.kind == "banner" and row.pool not in {"role", "weapon"})
                or (row.announced_on and not row.official)
                or (row.community_feed and (row.community_feed not in FEEDS
                                            or FEEDS[row.community_feed].game != row.game or row.official))
                or not row.aliases or not all(alias.strip() for alias in row.aliases)
                or parsed_url.scheme != "https" or not parsed_url.hostname):
            raise ValueError(f"卡池预告配置无效：{row.id}")
        for published_day in (row.estimated_on, row.announced_on):
            if published_day:
                date.fromisoformat(published_day)
    return rows


OFFICIAL_SOURCES = {
    "原神": {"genshin-cn", "genshin-cn-bili"},
    "崩坏：星穹铁道": {"starrail-cn", "starrail-cn-bili"},
    "绝区零": {"zzz-cn", "zzz-cn-bili"},
    "明日方舟": {"arknights-cn", "arknights-cn-bili"},
    "明日方舟：终末地": {"endfield-cn", "endfield-cn-bili"},
    "鸣潮": {"wuwa-cn", "wuwa-cn-bili"},
    "重返未来：1999": {"re1999-cn", "re1999-cn-weibo", "re1999-cn-bili", "gacha-core-cn"},
    "异环": {"nte-cn", "nte-cn-bili"},
    "白银之城": {"silverpalace-cn-launch", "silverpalace-cn-bili"},
    "蓝色星原：旅谣": {"promilia-cn", "promilia-cn-bili"},
    "最终幻想14": {"ffxiv-cn"},
}

PREVIEWS = load_catalog()

PREVIEW_VERSION_RE = re.compile(r"^[vV]?\s*(\d+(?:\.\d+)+)\s*(?:版本|版)?$")
GENERIC_BANNER_ALIAS = re.compile(
    r"^(?:\d+(?:\.\d+)+\s*版本)?(?:上半|下半|第一期|第二期)?"
    r"(?:角色|武器|光锥|音擎|代理人|干员|限定|常驻|活动|专属|复刻|返场|集录|自选|"
    r"祈愿|跃迁|唤取|寻访|调频|频段|独家频段|音擎频段|卡池|征集|棋盘|研募|弧盘|弧盘研募|角色研募|"
    r"限时剧目|限时独白|神铸赋形|武库申领|弦定观测|羁点观测|流光定影|溯回忆象|喧哗奏鸣|璀璨韵律|"
    r"浮声沉兵|卡牌召唤|概率\s*UP|一览|汇总|\s|[·/／、与和「」【】（）()])+$"
)


def normalize_preview_version(raw: str) -> str:
    clean = (raw or "").strip()
    if match := PREVIEW_VERSION_RE.fullmatch(clean):
        return match.group(1)
    return clean


def _strip_outer_quotes(segment: str) -> str:
    value = segment.strip()
    if len(value) >= 2 and value[0] == "「" and value[-1] == "」":
        return value[1:-1].strip()
    return value


def derive_manual_preview_aliases(
    kind: str,
    title: str,
    explicit_aliases: Sequence[str] | None = None,
) -> list[str]:
    clean_title = (title or "").strip()
    aliases: list[str] = []
    if clean_title:
        aliases.append(clean_title)
    for item in explicit_aliases or ():
        candidate = (item or "").strip()
        if candidate:
            aliases.append(candidate)

    if kind == "version":
        for match in re.finditer(r"「([^」]+)」", clean_title):
            inner = match.group(1).strip()
            if len(inner) >= 2 and inner != "版本更新":
                aliases.append(inner)
    elif kind == "banner":
        extracted: list[str] = []
        for match in re.finditer(r"「([^」]+)」", clean_title):
            extracted.append(match.group(1).strip())
        for major in clean_title.split(" · "):
            cleaned_major = _strip_outer_quotes(major)
            extracted.append(cleaned_major)
            for part in cleaned_major.split(" / "):
                sub = _strip_outer_quotes(part)
                sub = re.sub(r"[（(]返场[）)]$", "", sub).strip()
                extracted.append(sub)
        for item in extracted:
            if len(item) >= 2 and not GENERIC_BANNER_ALIAS.fullmatch(item):
                aliases.append(item)

    return list(dict.fromkeys(aliases))


def with_community_updates(snapshots, decisions=None):
    result = list(PREVIEWS)
    decision_map = decisions or {}
    for body, source, observed_at in snapshots:
        feed = FEEDS[source.key]
        if (source.game, source.url) != (feed.game, feed.url):
            continue
        try:
            rows, pending_rows = read_forecast_snapshot_full(body)
        except (TypeError, ValueError, KeyError):
            continue
        seeds = {(entry.id, entry.version): entry for entry in result if entry.community_feed == feed.key}
        result = [entry for entry in result if entry.community_feed != feed.key]

        effective_rows = []
        for row in rows:
            cand_key = row.get("candidate_key") or make_candidate_key(
                feed.key, row["version"], row.get("phase", ""), row.get("raw_slug") or row["id"],
            )
            decision = decision_map.get(cand_key)
            if decision and decision.status == "ignored":
                continue
            if decision and decision.status == "approved" and decision.title:
                merged_aliases = tuple(dict.fromkeys([
                    decision.title, *(decision.aliases or ()), *row.get("aliases", ()),
                ]))
                row = {**row, "title": decision.title, "aliases": list(merged_aliases)}
            effective_rows.append(row)

        for pending in pending_rows:
            cand_key = pending.get("candidate_key") or make_candidate_key(
                feed.key, pending["version"], pending.get("phase", ""), pending.get("raw_slug") or pending["id"],
            )
            decision = decision_map.get(cand_key)
            if not decision or decision.status != "approved" or not decision.title:
                continue
            merged_aliases = tuple(dict.fromkeys([
                decision.title, *(decision.aliases or ()), *pending.get("aliases", ()),
            ]))
            effective_rows.append({**pending, "title": decision.title, "aliases": list(merged_aliases)})

        # Also allow undated phase-2 rows in a newly discovered version to inherit a date window from phase-1 / version
        version_days = {
            r["version"]: r["estimated_on"]
            for r in effective_rows
            if r.get("estimated_on") and (r["kind"] == "version" or r.get("phase") in ("上半", "第一期"))
        }

        for row in effective_rows:
            seed = seeds.get((row["id"], row["version"]))
            day = row.get("estimated_on")
            if day:
                earlier, later = date_window(day)
                if seed:
                    earlier, later = min(earlier, seed.earliest), max(later, seed.latest)
                d = date.fromisoformat(day)
                estimate = f"预计 {d.month} 月 {d.day} 日前后"
            elif seed:
                earlier, later, estimate = seed.earliest, seed.latest, None
            elif row["version"] in version_days:
                earlier, later = date_window(version_days[row["version"]])
                estimate = None
            else:
                continue
            seed_aliases = seed.aliases if seed and (row["kind"] == "version"
                                                     or set(seed.aliases).intersection(row["aliases"])) else ()
            result.append(SchedulePreview(
                id=row["id"], game=feed.game, kind=row["kind"], version=row["version"], phase=row["phase"],
                pool="role" if row["kind"] == "banner" else "", title=seed.title if seed and row["kind"] == "version" else row["title"],
                aliases=tuple(dict.fromkeys([*row["aliases"], *seed_aliases])),
                earliest=earlier, latest=later, source=feed.name, url=feed.url, estimate=estimate,
                estimated_on=day, source_checked_at=observed_at, community_feed=feed.key,
            ))
    return result
WEAPON_TITLE = re.compile(r"武器|弧盘|限时独白|光锥|音擎|神铸赋形|武库申领|羁点观测")
MIXED_TITLE = re.compile(r"(?:角色|代理人|干员)\s*[/／、与和]\s*(?:武器|音擎|光锥)")
PHASES = {
    "上半": ("上半", "第一期"), "下半": ("下半", "第二期"),
    "第一期": ("上半", "第一期"), "第二期": ("下半", "第二期"),
}
VERSION = re.compile(r"(?<![\d.])(\d+\.\d+)\s*版本")
PUBLICATION_DAY = re.compile(r"^(?:发布日期：)?(\d{4}-\d{2}-\d{2})(?:[ T]|$)")
VERSION_RELEASE = re.compile(
    r"(?:将于|即将于|于)\s*(?:(20\d{2})年)?\s*(\d{1,2})月\s*(\d{1,2})日"
    r"(?:\s*\d{1,2}[:：]\d{2})?\s*(?:正式)?(?:开启|上线|更新|实装)"
)


def _official_source(preview, source, revision, announcement):
    if source.key not in OFFICIAL_SOURCES[preview.game] or actual_game_name(source, revision) != preview.game:
        return False
    if source.key == "gacha-core-cn":
        url = urlsplit(announcement.public_url(revision.url))
        return (url.hostname == "notice.sl916.com" and url.path == "/noticecp/client/query"
                and any(line.startswith("官方游戏内公告 #") for line in revision.body.splitlines()))
    return True


def _mentions(text, aliases):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return any(re.search(rf"(?<!\w){re.escape(unicodedata.normalize('NFKC', alias).casefold())}(?!\w)", normalized)
               for alias in aliases)


def _same_version(preview, title):
    number = version_number(title)
    return number == preview.version if number else _mentions(title, preview.aliases)


def _announced_release_day(preview, revision):
    dates = set()
    lower, upper = map(date.fromisoformat, (preview.earliest, preview.latest))
    for line in (revision.title + "\n" + revision.body).splitlines():
        for match in VERSION_RELEASE.finditer(line):
            subject = re.split(r"[。；！\n]", line[:match.start()])[-1]
            if (not _same_version(preview, subject)
                    or re.search(r"直播|前瞻(?:特别)?节目|前瞻通讯|维护|卡池|活动|预约|预下载", subject)):
                continue
            year, month, day = match.groups()
            for candidate_year in (int(year),) if year else range(lower.year, upper.year + 1):
                try:
                    candidate = date(candidate_year, int(month), int(day))
                except ValueError:
                    continue
                if lower <= candidate <= upper:
                    dates.add(candidate.isoformat())
    return next(iter(dates)) if len(dates) == 1 else None


def _official_match(preview, row, edition, catalog):
    event, source, revision, announcement = row
    if not _official_source(preview, source, revision, announcement):
        return False
    title = event.title
    starts = event.starts_on.isoformat()
    if preview.kind == "version":
        return (event.kind == "version" and preview.earliest <= starts <= preview.latest
                and not version_phase(title) and not any(phase in title for phase in PHASES)
                and _same_version(preview, title))
    if event.kind != "activity" or activity_type(preview.game, title, event.evidence_excerpt or "") != "banner":
        return False
    versions = set(VERSION.findall(title + "\n" + revision.title))
    if versions and versions != {preview.version}:
        return False
    mixed = bool(MIXED_TITLE.search(title))
    weapon = bool(WEAPON_TITLE.search(title)) and not mixed
    if not mixed and weapon != (preview.pool == "weapon"):
        return False

    excerpt = event.evidence_excerpt or ""
    # A combined announcement can still provide evidence for one role or weapon.
    words = title + "\n" + excerpt
    if min(item.earliest for item in edition) <= starts <= max(item.latest for item in edition):
        reused = any(item.id != preview.id and item.pool == preview.pool
                     and set(item.aliases).intersection(preview.aliases) for item in edition)
        overlaps_other_version = not versions and any(
            item.game == preview.game and item.kind == preview.kind and item.pool == preview.pool
            and item.version != preview.version and item.earliest <= starts <= item.latest
            and set(item.aliases).intersection(preview.aliases)
            for item in catalog
        )
        if (_mentions(words, preview.aliases) and not overlaps_other_version
                and (not reused or preview.earliest <= starts <= preview.latest)):
            return True

    # An explicit phase announcement can supersede a predicted lineup even when its names change.
    phases = {phase for phase in PHASES if phase in title}
    slot_phases = set(PHASES.get(preview.phase, (preview.phase,)))
    same_slot = [item for item in edition if item.phase in slot_phases and item.pool == preview.pool]
    return bool(versions and preview.earliest <= starts <= preview.latest and re.search(r"一览|汇总", title)
                and phases and phases <= slot_phases and len(same_slot) == 1)


def _official_announcement(preview, row):
    revision, source, announcement = row
    if not _official_source(preview, source, revision, announcement):
        return False
    if preview.kind == "version":
        return _announced_release_day(preview, revision) is not None
    title = revision.title
    if activity_type(preview.game, title) != "banner":
        return False
    if not MIXED_TITLE.search(title) and bool(WEAPON_TITLE.search(title)) != (preview.pool == "weapon"):
        return False
    versions = set(VERSION.findall(title))
    if versions:
        if versions != {preview.version}:
            return False
    else:
        stamp = PUBLICATION_DAY.match(revision.body.split("\n", 1)[0])
        earliest = date.fromisoformat(preview.earliest) - timedelta(days=14)
        if not stamp or not earliest.isoformat() <= stamp[1] <= preview.latest:
            return False
    return _mentions(title, preview.aliases)


def _edition_anchors(rows, announcements, catalog):
    anchors: dict[tuple[str, str], tuple[str, str]] = {}
    editions: dict[tuple[str, str], list[SchedulePreview]] = {}
    for item in catalog:
        editions.setdefault((item.game, item.version), []).append(item)

    for (game, version), items in editions.items():
        lower = min(item.earliest for item in items)
        upper = max(item.latest for item in items)

        # 1. Confirmed version event in DB
        version_events = [
            row for row in rows
            if row[0].kind == "version"
            and _official_source(items[0], row[1], row[2], row[3])
            and lower <= row[0].starts_on.isoformat() <= upper
            and not version_phase(row[0].title)
            and not any(phase in row[0].title for phase in PHASES)
            and (version_number(row[0].title) == version
                 or any(_same_version(item, row[0].title) for item in items if item.kind == "version"))
        ]
        if version_events:
            latest_event = max(version_events, key=lambda row: (row[2].observed_at, row[2].id))
            anchors[(game, version)] = (latest_event[0].starts_on.isoformat(), "version")
            continue

        # 2. Confirmed launch event in DB for this game within the edition window (for 1.0 launch)
        launch_events = [
            row for row in rows
            if row[0].kind == "launch"
            and (actual_game_name(row[1], row[2]) or row[1].game) == game
            and lower <= row[0].starts_on.isoformat() <= upper
        ]
        if launch_events:
            latest_launch = max(launch_events, key=lambda row: (row[2].observed_at, row[2].id))
            anchors[(game, version)] = (latest_launch[0].starts_on.isoformat(), "launch")
            continue

        # 3. Version preview in catalog (announced_on, verified official announcement, or estimated_on)
        version_previews = [item for item in items if item.kind == "version"]
        found_version_day = None
        for vp in version_previews:
            if vp.announced_on:
                found_version_day = vp.announced_on
                break
            verified_days = [
                (_announced_release_day(vp, row[0]), row[0].observed_at, row[0].id)
                for row in announcements if _official_announcement(vp, row)
            ]
            verified_days = [entry for entry in verified_days if entry[0]]
            if verified_days:
                found_version_day = max(verified_days, key=lambda entry: (entry[1], entry[2]))[0]
                break
            if vp.estimated_on:
                found_version_day = vp.estimated_on
                break
        if found_version_day:
            anchors[(game, version)] = (found_version_day, "version")
            continue

        # 4. Phase-1 (上半 / 第一期) banner in the same edition that already carries a date
        phase1_days = [
            item.announced_on or item.estimated_on
            for item in items
            if item.kind == "banner" and item.phase in ("上半", "第一期") and (item.announced_on or item.estimated_on)
        ]
        if phase1_days:
            anchors[(game, version)] = (min(phase1_days), "launch" if version == "1.0" else "version")

    return anchors


def _preview_title(preview: SchedulePreview, verified_title: str | None) -> str:
    fallback = normalize_event_title(preview.game, preview.kind, preview.title) or preview.title
    if not verified_title:
        return fallback
    normalized = normalize_event_title(preview.game, preview.kind, verified_title)
    if not normalized:
        return fallback
    if preview.kind == "version" and preview.version and version_number(normalized) != preview.version:
        return fallback
    return normalized


def schedule_previews(rows, announcements, active, catalog):
    anchors = _edition_anchors(rows, announcements, catalog)
    result = []
    for preview in active:
        edition = [item for item in catalog if (item.kind, item.game, item.version) == (
            preview.kind, preview.game, preview.version,
        )]
        matches = [row for row in rows if _official_match(preview, row, edition, catalog)]
        event, source, revision, announcement = max(
            matches, key=lambda row: (row[2].observed_at, row[2].id), default=(None, None, None, None),
        )
        common = {"id": preview.id, "game": preview.game, "version": preview.version, "kind": preview.kind,
                  "phase": preview.phase, "pool": preview.pool}
        if event is not None:
            url = announcement.public_url(revision.url)
            if urlsplit(url).scheme not in ("http", "https"):
                continue
            result.append({
                **common, "title": event.title, "status": "confirmed", "estimate": None,
                "estimated_on": None, "announced_on": None,
                "starts_on": event.starts_on, "ends_on": event.ends_on,
                "starts_at": event.starts_at, "ends_at": event.ends_at,
                "source": source.name, "url": url, "event_id": event.id,
                "source_checked_at": None,
            })
        else:
            verified = max(
                (row for row in announcements if _official_announcement(preview, row)),
                key=lambda row: (row[0].observed_at, row[0].id), default=None,
            )
            source_name, url = preview.source, preview.url
            verified_title: str | None = None
            if verified:
                revision, source, announcement = verified
                official_url = announcement.public_url(revision.url)
                if urlsplit(official_url).scheme in ("http", "https"):
                    verified_title, source_name, url = revision.title, source.name, official_url
                else:
                    verified = None
            title = _preview_title(preview, verified_title)
            announced_on = (_announced_release_day(preview, verified[0])
                            if verified and preview.kind == "version" else preview.announced_on)
            estimate = None if verified else preview.estimate
            estimated_on = None if verified else preview.estimated_on
            if preview.kind == "banner" and not announced_on and not estimated_on:
                anchor = anchors.get((preview.game, preview.version))
                if anchor:
                    anchor_day, anchor_kind = anchor
                    estimated_on = anchor_day
                    if not verified and not estimate:
                        anchor_label = "开服" if anchor_kind == "launch" else "版本"
                        if preview.phase in ("下半", "第二期"):
                            estimate = f"{preview.phase}日期待公布 · 暂按 {preview.version} {anchor_label}日期"
                        else:
                            estimate = f"预计随 {preview.version} {anchor_label}上线"
            result.append({
                **common, "title": title, "status": "official_preview" if preview.official or verified else "forecast",
                "estimate": estimate,
                "estimated_on": estimated_on, "starts_on": None, "ends_on": None,
                "announced_on": announced_on,
                "starts_at": None, "ends_at": None, "source": source_name, "url": url, "event_id": None,
                "source_checked_at": None if verified else preview.source_checked_at,
            })
    return result
