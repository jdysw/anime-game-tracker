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
WEAPON_TITLE = re.compile(r"武器|弧盘|限时独白|光锥|音擎|神铸赋形|(?:武库|重构)申领|羁点观测")
MIXED_TITLE = re.compile(r"(?:角色|代理人|干员)\s*[/／、与和]\s*(?:武器|音擎|光锥)")
PHASES = {
    "上半": ("上半", "第一期"), "下半": ("下半", "第二期"),
    "第一期": ("上半", "第一期"), "第二期": ("下半", "第二期"),
}
VERSION = re.compile(r"(?<![\d.])(\d+\.\d+)\s*版本")
PUBLICATION_DAY = re.compile(r"^(?:发布日期：)?(\d{4}-\d{2}-\d{2})(?:[ T]|$)")
VERSION_RELEASE = re.compile(
    r"(?:将于|即将于|于)\s*(?:(20\d{2})年)?\s*(\d{1,2})月\s*(\d{1,2})日"
    r"(?:\s*\d{1,2}[:：]\d{2})?\s*(?:(?:版本)?(?:更新|维护)(?:完成)?后\s*)?(?:正式)?(?:开启|上线|更新|实装)"
)
RECAP_TITLE = re.compile(r"前瞻(?:特别)?(?:节目)?回顾|情报回顾|版本前瞻|汇总|一览|长图")
BANNER_SECTION_RE = re.compile(
    r"限定棋盘|弧盘研募|活动祈愿|神铸赋形|活动跃迁|活动唤取|特许寻访|重构寻访|"
    r"武库申领|重构申领|限时寻访|活动征集|限时征集|独家频段|音擎频段|弦定观测|羁点观测|限时剧目|限时独白"
)
BANNER_WINDOW_RE = re.compile(
    r"(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
    r"(?:\s*(?:(?:版本|级本)?(?:更新|维护)+(?:完成)?后))?"
    r"\s*[-~～—至]\s*"
    r"(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
)
RECAP_SECTION_STOP_RE = re.compile(r"^(?:弧盘研募|全新角色|全新版本活动|版本福利|新区域|新角色预告)")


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


def _announced_banner_window(preview, revision):
    raw_lines = (revision.body + "\n" + (getattr(revision, "ocr_text", None) or "")).splitlines()
    lines = [line.strip() for line in raw_lines if line.strip()]
    if not lines:
        return None
    in_section = False
    hits: list[tuple[int, bool]] = []
    for idx, line in enumerate(lines):
        if BANNER_SECTION_RE.search(line):
            in_section = True
        elif RECAP_SECTION_STOP_RE.match(line):
            in_section = False
        if _mentions(line, preview.aliases):
            hits.append((idx, in_section))
    section_hits = [idx for idx, sec in hits if sec]
    candidates_idx = section_hits or [idx for idx, _ in hits]
    if not candidates_idx:
        return None

    lower, upper = map(date.fromisoformat, (preview.earliest, preview.latest))
    found: set[tuple[str, str | None, str, str | None]] = set()
    for idx in candidates_idx:
        for j in range(idx, min(len(lines), idx + 7)):
            if j > idx and RECAP_SECTION_STOP_RE.match(lines[j]):
                break
            match = BANNER_WINDOW_RE.search(lines[j])
            if not match:
                continue
            s_year, s_month, s_day, s_hour, s_min, e_year, e_month, e_day, e_hour, e_min = match.groups()
            start_candidates = []
            for y in (int(s_year),) if s_year else range(lower.year, upper.year + 1):
                try:
                    d = date(y, int(s_month), int(s_day))
                except ValueError:
                    continue
                if lower <= d <= upper:
                    start_candidates.append(d)
            if not start_candidates:
                continue
            start_day = start_candidates[0]
            end_candidates = []
            for y in (int(e_year),) if e_year else (start_day.year, start_day.year + 1):
                try:
                    d = date(y, int(e_month), int(e_day))
                except ValueError:
                    continue
                if start_day <= d <= start_day + timedelta(days=90):
                    end_candidates.append(d)
            if not end_candidates:
                continue
            end_day = end_candidates[0]
            starts_at = f"{int(s_hour):02d}:{s_min}" if s_hour else None
            ends_at = f"{int(e_hour):02d}:{e_min}" if e_hour else None
            found.add((start_day.isoformat(), starts_at, end_day.isoformat(), ends_at))
            break
    return next(iter(found)) if len(found) == 1 else None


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

    return bool(versions and preview.earliest <= starts <= preview.latest
                and _explicit_banner_slot(preview, title, edition))


def _explicit_banner_slot(preview, title, edition):
    # A complete lineup for a unique slot can correct names without matching old aliases.
    phases = {phase for phase in PHASES if phase in title}
    slot_phases = set(PHASES.get(preview.phase, (preview.phase,)))
    same_slot = [item for item in edition if item.phase in slot_phases and item.pool == preview.pool]
    return bool(re.search(r"一览|汇总", title) and phases and phases <= slot_phases and len(same_slot) == 1)


def _official_announcement(preview, row, edition=()):
    revision, source, announcement = row
    if not _official_source(preview, source, revision, announcement):
        return False
    if preview.kind == "version":
        return _announced_release_day(preview, revision) is not None
    title = revision.title
    if activity_type(preview.game, title) != "banner":
        if not RECAP_TITLE.search(title):
            return False
        versions = set(VERSION.findall(title)) or set(VERSION.findall(revision.body))
        if versions != {preview.version}:
            return False
        combined = "\n".join(part for part in (revision.body, getattr(revision, "ocr_text", None) or "") if part)
        has_banner_section = (
            bool(BANNER_SECTION_RE.search(combined))
            or activity_type(preview.game, "", combined) == "banner"
        )
        return has_banner_section and _mentions(combined, preview.aliases)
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
    return _mentions(title, preview.aliases) or bool(
        versions and _explicit_banner_slot(preview, title, edition)
    )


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
            anchors[(game, version)] = (latest_event[0].starts_on.isoformat(), "version", True)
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
            anchors[(game, version)] = (latest_launch[0].starts_on.isoformat(), "launch", True)
            continue

        # 3. Version preview in catalog (announced_on, verified official announcement, or estimated_on)
        version_previews = [item for item in items if item.kind == "version"]
        found_version_day = None
        found_version_announced = False
        for vp in version_previews:
            if vp.announced_on:
                found_version_day = vp.announced_on
                found_version_announced = True
                break
            verified_days = [
                (_announced_release_day(vp, row[0]), row[0].observed_at, row[0].id)
                for row in announcements if _official_announcement(vp, row)
            ]
            verified_days = [entry for entry in verified_days if entry[0]]
            if verified_days:
                found_version_day = max(verified_days, key=lambda entry: (entry[1], entry[2]))[0]
                found_version_announced = True
                break
            if vp.estimated_on:
                found_version_day = vp.estimated_on
                break
        if found_version_day:
            anchors[(game, version)] = (found_version_day, "version", found_version_announced)
            continue

        # 4. Phase-1 (上半 / 第一期) banner in the same edition that already carries a date
        phase1_announced = [
            item.announced_on
            for item in items
            if item.kind == "banner" and item.phase in ("上半", "第一期") and item.announced_on
        ]
        if phase1_announced:
            anchors[(game, version)] = (min(phase1_announced), "launch" if version == "1.0" else "version", True)
            continue
        phase1_estimated = [
            item.estimated_on
            for item in items
            if item.kind == "banner" and item.phase in ("上半", "第一期") and item.estimated_on
        ]
        if phase1_estimated:
            anchors[(game, version)] = (min(phase1_estimated), "launch" if version == "1.0" else "version", False)

    return anchors


COMPLETE_BANNER_LINEUP = re.compile(r"(?:卡池|祈愿|跃迁|寻访|招募|频段|阵容)(?:名单|阵容)?(?:一览|汇总|完整名单)")
BANNER_TARGET_CANCELLED = r"(?:取消(?:概率)?\s*UP|不再(?:参与|加入|进入)(?:本期|该期)?(?:卡池|祈愿|跃迁|寻访)|不再(?:概率)?\s*UP)"


def _banner_targets(text: str) -> list[str]:
    return [item.strip() for item in re.split(r"\s*/\s*|、", text) if item.strip()]


def _banner_target_name(target: str) -> str:
    return re.sub(r"[（(]返场[）)]$", "", target).strip("「」『』【】 ")


def _banner_target_cancelled(target: str, statement: str) -> bool:
    name = _banner_target_name(target)
    if not name:
        return False
    pattern = rf"(?:^|[：:。；！、，\s「『【]){re.escape(name)}[」』】]?\s*{BANNER_TARGET_CANCELLED}(?=$|[。；！、，\s])"
    return bool(re.search(pattern, statement, flags=re.IGNORECASE | re.MULTILINE))


def _without_cancelled_banner_targets(title: str, statement: str) -> str:
    pool, separator, targets = title.partition(" · ")
    if not separator:
        return "卡池预告" if _banner_target_cancelled(title, statement) else title
    if _banner_target_cancelled(pool, statement):
        return targets
    names = _banner_targets(targets)
    remaining = [target for target in names if not _banner_target_cancelled(target, statement)]
    if len(remaining) == len(names):
        return title
    return f"{pool} · {' / '.join(remaining)}" if remaining else pool


def _preview_title(preview: SchedulePreview, previous: str, official: str, *, complete_lineup=False) -> str:
    candidate = normalize_event_title(preview.game, preview.kind, official)
    if not candidate:
        return previous
    if preview.kind == "version":
        if version_number(candidate) != preview.version or version_phase(candidate):
            return previous
        # A date-only notice does not supersede an earlier version name.
        return candidate if "版本「" in candidate or "版本「" not in previous else previous

    if GENERIC_BANNER_ALIAS.fullmatch(re.sub(r"(?:开启|预告|公告|说明)$", "", candidate).strip()):
        return previous
    updated = _without_cancelled_banner_targets(previous, official)
    if updated != previous or re.search(BANNER_TARGET_CANCELLED, official, flags=re.IGNORECASE):
        return updated
    new_pool, new_separator, new_targets = candidate.partition(" · ")
    old_pool, old_separator, old_targets = previous.partition(" · ")
    if new_separator:
        if complete_lineup or not old_separator:
            return candidate
        if _mentions(new_pool, (_banner_target_name(old_targets),)):
            old_targets = old_pool
        targets = {}
        for target in _banner_targets(new_targets) + _banner_targets(old_targets):
            targets.setdefault(_banner_target_name(target), target)
        return f"{new_pool} · {' / '.join(targets.values())}"
    if " · " in previous:
        # The catalog contains both pool-first and character-first titles.
        # A notice naming just one of those components supplies no replacement.
        aliases = derive_manual_preview_aliases("banner", previous)[1:]
        if _mentions(candidate, aliases):
            return previous
        if candidate.endswith("祈愿") and old_pool.endswith("祈愿"):
            return f"{candidate} · {old_targets}"
    return candidate


def _announcement_titles(preview, revision):
    if preview.kind == "version":
        # Restrict body evidence to the explicit subject of a release statement.
        for line in revision.body.splitlines():
            for match in VERSION_RELEASE.finditer(line):
                subject = re.split(r"[。；！]", line[:match.start()])[-1]
                if re.search(r"^\s*[vV]?\d+\.\d+\s*版本\s*[「『【]", subject):
                    yield subject
    yield revision.title


def _official_title_announcement(preview, row, edition):
    if _official_announcement(preview, row, edition):
        return True
    revision, source, announcement = row
    if not _official_source(preview, source, revision, announcement):
        return False
    if preview.kind == "banner":
        if set(VERSION.findall(revision.title)) != {preview.version}:
            return False
        # A standalone correction must identify one catalog entry unambiguously.
        affected = []
        for item in edition:
            title = normalize_event_title(item.game, item.kind, item.title) or item.title
            if _without_cancelled_banner_targets(title, revision.title) != title:
                affected.append(item.id)
        return affected == [preview.id]
    title = normalize_event_title(preview.game, preview.kind, revision.title)
    return bool(version_number(title) == preview.version and "版本「" in title
                and not version_phase(title) and activity_type(preview.game, revision.title) != "banner")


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
        title_announcements = [
            row for row in announcements if _official_title_announcement(preview, row, edition)
            and urlsplit(row[2].public_url(row[0].url)).scheme in ("http", "https")
        ]
        verified = max(
            (row for row in title_announcements if _official_announcement(preview, row, edition)),
            key=lambda row: (row[0].observed_at, row[0].id), default=None,
        )
        title_evidence = [(row[0], None) for row in title_announcements]
        if event is not None:
            title_evidence.append((revision, event.title))
        title = normalize_event_title(preview.game, preview.kind, preview.title) or preview.title
        for evidence_revision, published_title in sorted(
            title_evidence, key=lambda entry: (entry[0].observed_at, entry[0].id, entry[1] is None),
        ):
            titles = (published_title,) if published_title is not None else _announcement_titles(preview, evidence_revision)
            complete = bool(COMPLETE_BANNER_LINEUP.search(evidence_revision.title))
            for official_title in titles:
                if preview.kind == "banner" and published_title is None and activity_type(preview.game, official_title) != "banner":
                    continue
                title = _preview_title(preview, title, official_title, complete_lineup=complete)
            if preview.kind == "banner":
                title = _without_cancelled_banner_targets(title, evidence_revision.body)

        if event is not None:
            url = announcement.public_url(revision.url)
            if urlsplit(url).scheme not in ("http", "https"):
                continue
            result.append({
                **common, "title": title, "status": "confirmed", "estimate": None,
                "estimated_on": None, "announced_on": None,
                "starts_on": event.starts_on, "ends_on": event.ends_on,
                "starts_at": event.starts_at, "ends_at": event.ends_at,
                "source": source.name, "url": url, "event_id": event.id,
                "source_checked_at": None,
            })
        else:
            source_name, url = preview.source, preview.url
            if verified:
                revision, source, announcement = verified
                source_name, url = source.name, announcement.public_url(revision.url)
            is_official_preview = preview.official or bool(verified)
            announced_on = (_announced_release_day(preview, verified[0])
                            if verified and preview.kind == "version" else preview.announced_on)
            estimate = None if verified else preview.estimate
            estimated_on = None if verified else preview.estimated_on
            starts_at = None
            ends_on = None
            ends_at = None
            if verified and preview.kind == "banner":
                if window := _announced_banner_window(preview, verified[0]):
                    announced_on, starts_at, ends_on, ends_at = window
                    estimated_on = None
                    estimate = None
            if preview.kind == "banner" and not announced_on:
                anchor = anchors.get((preview.game, preview.version))
                if anchor:
                    anchor_day, anchor_kind, anchor_announced = anchor
                    if preview.phase not in ("下半", "第二期") and anchor_announced and is_official_preview:
                        announced_on = anchor_day
                        estimated_on = None
                        estimate = None
                    elif not estimated_on:
                        estimated_on = anchor_day
                        if not estimate:
                            anchor_label = "开服" if anchor_kind == "launch" else "版本"
                            if preview.phase in ("下半", "第二期"):
                                estimate = f"{preview.phase}日期待公布 · 暂按 {preview.version} {anchor_label}日期"
                            else:
                                estimate = f"预计随 {preview.version} {anchor_label}上线"
            result.append({
                **common, "title": title, "status": "official_preview" if is_official_preview else "forecast",
                "estimate": estimate,
                "estimated_on": estimated_on, "starts_on": None, "ends_on": ends_on,
                "announced_on": announced_on,
                "starts_at": starts_at, "ends_at": ends_at, "source": source_name, "url": url, "event_id": None,
                "source_checked_at": None if verified else preview.source_checked_at,
            })
    return result
