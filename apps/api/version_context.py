import re
from collections import defaultdict
from datetime import timedelta

from workers.version_evidence import version_number, version_phase

VERSION_HASHTAG = re.compile(r"#重返未来(\d+\.\d+)(?:新主线|版本)[^#]*#")
QUOTED_NAME = re.compile(r"「([^」]{2,36})」")
LOOKBACK = timedelta(days=100)


def _dedupe_key(row):
    event, source, _, _ = row
    number = version_number(event.title)
    if not number:
        return ("event", event.id)
    return (source.game, number, version_phase(event.title), event.starts_on,
            event.starts_at, event.ends_on, event.ends_at)


class VersionContext:
    def __init__(self, versions):
        self.canonical = {}
        self.same_version_sources = defaultdict(list)
        self.by_game = defaultdict(list)
        self._announcements = defaultdict(list)
        groups = {}
        for row in sorted(versions, key=lambda item: item[0].id):
            event, source, _, announcement = row
            primary = groups.setdefault(_dedupe_key(row), row)
            self.canonical[event.id] = primary
            self._announcements[announcement.id].append(primary)
            if primary[0].id == event.id:
                self.by_game[source.game].append(row)
            else:
                self.same_version_sources[primary[0].id].append(row)

    def for_activity(self, row):
        event, source, revision, announcement = row
        versions = [
            version for version in self.by_game[source.game]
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
        if not number and source.game == "重返未来：1999":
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
        return None

    def for_phase(self, row):
        event, source, _, _ = row
        phase = version_phase(event.title)
        number = version_number(event.title)
        if not phase or not number:
            return None
        matches = [
            version for version in self.by_game[source.game]
            if version_number(version[0].title) == number and not version_phase(version[0].title)
            and timedelta(0) <= event.starts_on - version[0].starts_on <= LOOKBACK
        ]
        return matches[0] if len(matches) == 1 else None
