import re
from collections import defaultdict
from datetime import timedelta

from apps.api.calendar_visibility import activity_type
from apps.api.game_identity import actual_game_name
from apps.api.version_evidence import version_number, version_phase

VERSION_HASHTAG = re.compile(r"#重返未来(\d+\.\d+)(?:新主线|版本)[^#]*#")
QUOTED_NAME = re.compile(r"「([^」]{2,36})」")
LOOKBACK = timedelta(days=100)
BANNER_PHASE = re.compile(
    r"([上下])半(?!年)(?:期|场|阶段)?|(?<![\d一二三四五六七八九十])(?:第\s*)?([一二12])\s*期"
)
PERMANENT_BANNER = re.compile(r"^\s*常驻|常驻(?:卡池|祈愿|跃迁|寻访|征集|招募|频段|调频|唤取)")
# Official recap windows cover every simultaneous role and weapon pool,
# including reruns without a separate preview record.
OFFICIAL_BANNER_PHASE_WINDOWS = {
    ("nte-cn-bili", "1.6", "2026-12-17", "2027-01-07", "05:59"): "上半",
    ("nte-cn-bili", "1.6", "2027-01-07", "2027-01-28", "05:59"): "下半",
}


def banner_phase_from_text(text):
    # Bracketed pool/character names can contain words that resemble a phase label.
    text = re.sub(r"[「『【《][^」』】》]*[」』】》]", "", text or "")
    phases = {
        "上半" if half == "上" or number in {"一", "1"} else "下半"
        for half, number in BANNER_PHASE.findall(text)
    }
    return next(iter(phases)) if len(phases) == 1 else None


def _dedupe_key(event, game):
    number = version_number(event.title)
    if not number or game is None:
        return ("event", event.id)
    return (game, number, version_phase(event.title), event.starts_on,
            event.starts_at, event.ends_on, event.ends_at)


def _before_boundary(day, clock, boundary):
    boundary_day, boundary_clock = boundary
    return day < boundary_day or (
        day == boundary_day and clock is not None and boundary_clock is not None and clock <= boundary_clock
    )


def _opening(rows):
    days = {event.starts_on for event in rows}
    if len(days) != 1:
        return None
    clocks = {event.starts_at for event in rows if event.starts_at is not None}
    return next(iter(days)), next(iter(clocks)) if len(clocks) == 1 else None


class VersionContext:
    def __init__(self, versions, banners=()):
        self.canonical = {}
        self.same_version_sources = defaultdict(list)
        self.by_game = defaultdict(list)
        self._announcements = defaultdict(list)
        self._banner_groups = defaultdict(list)
        self._banner_cutovers = {}
        groups = {}
        for row in sorted(versions, key=lambda item: item[0].id):
            event, source, revision, announcement = row
            game = actual_game_name(source, revision)
            primary = groups.setdefault(_dedupe_key(event, game), row)
            self.canonical[event.id] = primary
            if game is None:
                continue
            self._announcements[announcement.id].append(primary)
            if primary[0].id == event.id:
                self.by_game[game].append(row)
            else:
                self.same_version_sources[primary[0].id].append(row)
        for row in banners:
            event, source, revision, _ = row
            game = actual_game_name(source, revision)
            if (game and not PERMANENT_BANNER.search(event.title)
                    and activity_type(game, event.title, event.evidence_excerpt or "") == "banner"
                    and (parent := self.for_activity(row)) is not None):
                base = self.for_phase(parent) or parent
                self._banner_groups[base[0].id].append(row)

    def for_activity(self, row):
        event, source, revision, announcement = row
        game = actual_game_name(source, revision)
        versions = [
            version for version in self.by_game.get(game, ())
            if timedelta(0) <= event.starts_on - version[0].starts_on <= LOOKBACK
        ]
        if not versions:
            return None
        same_announcement = {
            version[0].id: version for version in self._announcements[announcement.id]
            if version in versions
        }
        if len(same_announcement) == 1:
            return next(iter(same_announcement.values()))

        number = next((value for text in (event.title, event.evidence_excerpt or "", revision.title)
                       if (value := version_number(text))), None)
        if not number and game == "重返未来：1999":
            hashtag = VERSION_HASHTAG.search(revision.body)
            number = hashtag[1] if hashtag else None
        if number:
            matches = [
                version for version in versions
                if version_number(version[0].title) == number and not version_phase(version[0].title)
            ]
            if len(matches) == 1:
                selected = matches[0]
                if not any(version[0].starts_on > selected[0].starts_on
                           and (other := version_number(version[0].title)) and other != number
                           for version in versions):
                    return selected
            return None

        relative = event.evidence_excerpt or ""
        version_name = QUOTED_NAME.search(relative) if "版本更新后" in relative else None
        if version_name:
            matches = [version for version in versions if version_name[0] in version[0].title
                       and version[0].starts_on == event.starts_on]
            if len(matches) == 1:
                return matches[0]

        name = QUOTED_NAME.search(revision.title)
        if name:
            matches = [
                version for version in versions
                if version[0].starts_on == event.starts_on
                and any(name[0] in line and ("活动" in line or "开启" in line)
                        for line in version[2].body.splitlines())
            ]
            if len(matches) == 1:
                return matches[0]

        # Safe fallback: limited-duration (<= 60d) activities/banners starting within 45d of
        # a confirmed numbered major version (excluding unnumbered hotfixes and phase notices).
        if event.ends_on is not None and timedelta(0) <= (event.ends_on - event.starts_on) <= timedelta(days=60):
            numbered = [
                version for version in versions
                if version_number(version[0].title)
                and not version_phase(version[0].title)
                and timedelta(0) <= (event.starts_on - version[0].starts_on) <= timedelta(days=45)
            ]
            if numbered:
                latest_day = max(version[0].starts_on for version in numbered)
                latest_versions = [version for version in numbered if version[0].starts_on == latest_day]
                if len({version_number(version[0].title) for version in latest_versions}) == 1:
                    return latest_versions[0]
        return None

    def for_phase(self, row):
        event, source, revision, _ = row
        phase = version_phase(event.title)
        number = version_number(event.title)
        if not phase or not number:
            return None
        matches = [
            version for version in self.by_game.get(actual_game_name(source, revision), ())
            if version_number(version[0].title) == number and not version_phase(version[0].title)
            and timedelta(0) <= event.starts_on - version[0].starts_on <= LOOKBACK
        ]
        return matches[0] if len(matches) == 1 else None

    def for_banner_phase(self, row, parent):
        event, source, revision, _ = row
        if PERMANENT_BANNER.search(event.title):
            return None
        for text in (event.title, event.evidence_excerpt, revision.title):
            if phase := banner_phase_from_text(text):
                return phase
        if event.ends_on is not None:
            window = (source.key, version_number(revision.title), event.starts_on.isoformat(),
                      event.ends_on.isoformat(), event.ends_at or "05:59")
            if phase := OFFICIAL_BANNER_PHASE_WINDOWS.get(window):
                return phase
        if parent is None:
            return "同期" if "版本同期" in event.title else None

        parent = self.for_phase(parent) or parent
        base = parent[0]
        versions = self.by_game.get(actual_game_name(source, revision), ())
        if base.id not in self._banner_cutovers:
            self._banner_cutovers[base.id] = self._banner_cutover(base, versions)
        lower, conflicting = self._banner_cutovers[base.id]
        if conflicting or (event.ends_on is not None and event.ends_on < event.starts_on):
            return "同期"

        next_version = min(
            (version[0].starts_on for version in versions if version[0].starts_on > base.starts_on
             and version_number(version[0].title) and not version_phase(version[0].title)),
            default=None,
        )
        if next_version and event.ends_on and event.ends_on > next_version:
            return "同期"
        if lower:
            lower_day, lower_clock = lower
            if (event.ends_on is not None and base.starts_on <= event.starts_on < lower_day
                    and _before_boundary(event.ends_on, event.ends_at, lower)):
                return "上半"
            if event.starts_on >= lower_day and (
                event.starts_on > lower_day or lower_clock is None
                or event.starts_at is None or event.starts_at >= lower_clock
            ):
                return "下半"
            # A short rerun rotation can start just ahead of the main banner handoff.
            if (event.ends_on is not None and "轮换征集" in event.title
                    and 1 <= (lower_day - event.starts_on).days <= 2
                    and 12 <= (event.ends_on - event.starts_on).days <= 16):
                return "下半"
            return "同期"

        # Without a handoff, infer only windows shaped like a normal half of a numbered release.
        if event.ends_on is None:
            return "同期"
        start_offset = (event.starts_on - base.starts_on).days
        end_offset = (event.ends_on - base.starts_on).days
        if version_number(base.title):
            if 0 <= start_offset <= 2 and 17 <= end_offset <= 24 and (
                next_version is None or (next_version - base.starts_on).days >= 28
            ):
                return "上半"
            if 18 <= start_offset <= 24 and 35 <= end_offset <= 49 and 12 <= end_offset - start_offset <= 26:
                return "下半"
            if ("轮换征集" in event.title and next_version and 18 <= start_offset <= 24
                    and 12 <= end_offset - start_offset <= 16
                    and 0 <= (next_version - event.ends_on).days <= 3):
                return "下半"
        return "同期"

    def _banner_cutover(self, base, versions):
        phases = [
            row[0] for row in versions if version_phase(row[0].title) == "下半"
            and (parent := self.for_phase(row)) is not None and parent[0].id == base.id
        ]
        if phases:
            opening = _opening(phases)
            return opening, opening is None

        banners = self._banner_groups.get(base.id, ())
        named = [
            event for event, _, revision, _ in banners
            if (banner_phase_from_text(event.title) or banner_phase_from_text(event.evidence_excerpt)
                or banner_phase_from_text(revision.title)) == "下半"
        ]
        if named:
            opening = _opening(named)
            return opening, opening is None

        early = [
            event for event, *_ in banners if event.ends_on
            and 0 <= (event.starts_on - base.starts_on).days <= 2
            and 12 <= (event.ends_on - base.starts_on).days <= 27
        ]
        late = [
            event for event, *_ in banners if event.ends_on
            and 14 <= (event.starts_on - base.starts_on).days <= 27
            and 10 <= (event.ends_on - event.starts_on).days <= 28
            and any(
                0 <= (event.starts_on - first.ends_on).days <= 1
                and _before_boundary(first.ends_on, first.ends_at, (event.starts_on, event.starts_at))
                for first in early
            )
        ]
        opening = _opening(late)
        return opening, bool(late and opening is None)
