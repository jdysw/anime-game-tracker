import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlsplit

from apps.api.calendar_visibility import activity_type
from apps.api.game_identity import actual_game_name


@dataclass(frozen=True)
class BannerPreview:
    game: str
    version: str
    phase: str
    pool: str
    title: str
    aliases: tuple[str, ...]
    earliest: str
    latest: str
    estimate: str | None
    source: str
    url: str
    official: bool = False


NTE_COMMUNITY = "https://www.taptap.cn/moment/877650513565322972"
WUWA_COMMUNITY = "https://www.reddit.com/r/WutheringWavesLeaks/comments/1y8hxga/echo_crossing_new_horizons_weekly_questions/"
SILVER_PREVIEW = "https://www.taptap.cn/moment/878326657973223701"

# These are reviewed announcements and forecasts. The matching windows are internal bounds, not display dates.
PREVIEWS = (
    BannerPreview("异环", "1.6", "上半", "role", "妮夏", ("妮夏",), "2026-12-14", "2027-01-03",
                  "预计 12 月 17 日后", "TapTap 社区预测", NTE_COMMUNITY),
    BannerPreview("异环", "1.6", "下半", "role", "绘莉", ("绘莉", "繪莉"), "2027-01-04", "2027-01-29",
                  None, "TapTap 社区预测", NTE_COMMUNITY),
    BannerPreview("鸣潮", "4.0", "上半", "role", "安娜", ("安娜",), "2026-12-20", "2027-01-08",
                  "预计 12 月 22 日随版本开启", "鸣潮社区预测", WUWA_COMMUNITY),
    BannerPreview("鸣潮", "4.0", "下半", "role", "露希尔", ("露希尔", "露希爾"), "2027-01-09", "2027-01-31",
                  "预计 1 月 13 日前后", "鸣潮社区预测", WUWA_COMMUNITY),
    BannerPreview("白银之城", "1.0", "第一期", "role", "灰姑娘 · 蝼蚁的复仇",
                  ("灰姑娘", "蝼蚁的复仇"), "2026-12-14", "2027-01-24", None, "官方公测前瞻", SILVER_PREVIEW, True),
    BannerPreview("白银之城", "1.0", "第一期", "weapon", "石中流火之谜 · 她心、炉芯",
                  ("石中流火之谜", "她心、炉芯"), "2026-12-14", "2027-01-24", None, "官方公测前瞻", SILVER_PREVIEW, True),
    BannerPreview("白银之城", "1.0", "第二期", "role", "红蔷薇 · 血色圣像枝头的玫瑰",
                  ("红蔷薇", "血色圣像枝头的玫瑰"), "2026-12-14", "2027-01-24", None, "官方公测前瞻", SILVER_PREVIEW, True),
    BannerPreview("白银之城", "1.0", "第二期", "weapon", "血洗礼之谜 · 蔷薇战争",
                  ("血洗礼之谜", "蔷薇战争"), "2026-12-14", "2027-01-24", None, "官方公测前瞻", SILVER_PREVIEW, True),
)

OFFICIAL_SOURCES = {
    "异环": {"nte-cn", "nte-cn-bili"},
    "鸣潮": {"wuwa-cn"},
    "白银之城": {"silverpalace-cn-launch"},
}
WEAPON_TITLE = re.compile(r"武器活动唤取|弧盘研募|限时独白")
MIXED_TITLE = re.compile(r"角色\s*[/／、与和]\s*武器")
PHASES = {
    "上半": ("上半", "第一期"), "下半": ("下半", "第二期"),
    "第一期": ("上半", "第一期"), "第二期": ("下半", "第二期"),
}
VERSION = re.compile(r"(?<![\d.])(\d+\.\d+)\s*版本")
PUBLICATION_DAY = re.compile(r"^(?:发布日期：)?(\d{4}-\d{2}-\d{2})(?:[ T]|$)")


def _official_match(preview, row):
    event, source, revision, announcement = row
    if (source.key not in OFFICIAL_SOURCES[preview.game]
            or actual_game_name(source, revision) != preview.game
            or activity_type(preview.game, event.title, event.evidence_excerpt or "") != "banner"):
        return False
    title = event.title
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
    starts = event.starts_on.isoformat()
    edition = [item for item in PREVIEWS if (item.game, item.version) == (preview.game, preview.version)]
    if min(item.earliest for item in edition) <= starts <= max(item.latest for item in edition):
        if any(alias in words for alias in preview.aliases):
            return True

    # An explicit phase announcement can supersede a predicted lineup even when its names change.
    phases = {phase for phase in PHASES if phase in title}
    return bool(versions and preview.earliest <= starts <= preview.latest and re.search(r"一览|汇总", title)
                and phases and phases <= set(PHASES[preview.phase]))


def _official_announcement(preview, row):
    revision, source, _ = row
    if source.key not in OFFICIAL_SOURCES[preview.game] or actual_game_name(source, revision) != preview.game:
        return False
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
    return any(alias in title for alias in preview.aliases)


def banner_previews(rows, announcements, today: date):
    active = [preview for preview in PREVIEWS if today.isoformat() <= preview.latest]
    result = []
    for preview in active:
        matches = [row for row in rows if _official_match(preview, row)]
        event, source, revision, announcement = max(
            matches, key=lambda row: (row[2].observed_at, row[2].id), default=(None, None, None, None),
        )
        common = {"game": preview.game, "version": preview.version, "phase": preview.phase, "pool": preview.pool}
        if event is not None:
            url = announcement.public_url(revision.url)
            if urlsplit(url).scheme not in ("http", "https"):
                continue
            result.append({
                **common, "title": event.title, "status": "confirmed", "estimate": None,
                "starts_on": event.starts_on, "ends_on": event.ends_on,
                "starts_at": event.starts_at, "ends_at": event.ends_at,
                "source": source.name, "url": url, "event_id": event.id,
            })
        else:
            verified = max(
                (row for row in announcements if _official_announcement(preview, row)),
                key=lambda row: (row[0].observed_at, row[0].id), default=None,
            )
            title, source_name, url = preview.title, preview.source, preview.url
            if verified:
                revision, source, announcement = verified
                official_url = announcement.public_url(revision.url)
                if urlsplit(official_url).scheme in ("http", "https"):
                    title, source_name, url = revision.title, source.name, official_url
                else:
                    verified = None
            result.append({
                **common, "title": title, "status": "official_preview" if preview.official or verified else "forecast",
                "estimate": None if verified else preview.estimate, "starts_on": None, "ends_on": None,
                "starts_at": None, "ends_at": None, "source": source_name, "url": url, "event_id": None,
            })
    return result
