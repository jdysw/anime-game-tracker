import re

from workers.cn_games_review import cn_official_candidates
from workers.official_review import review_official_source

BANNER_HEADING = re.compile(r"(?:限时(?:剧目|独白)\s*[「【][^」】\n]+[」】]|[「【][^」】\n]+[」】]\s*限时(?:剧目|独白))")
TIME_LABEL = re.compile(r"(?:活动|开放|破幕|卡池|剧目|独白)时间\s*[：:]")


def silverpalace_banner_candidates(title, body):
    headings = list(BANNER_HEADING.finditer(body))
    if not headings:
        if not BANNER_HEADING.search(title):
            return []
        return cn_official_candidates(title, body, kind="activity",
                                      schedule_text=_schedule_text(body))
    candidates = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        candidates.extend(cn_official_candidates(
            heading[0], body, kind="activity", schedule_text=_schedule_text(body[heading.end():end]),
        ))
    return candidates


def _schedule_text(section):
    lines = section.splitlines()
    windows = []
    for index, line in enumerate(lines):
        if match := TIME_LABEL.search(line):
            remainder = line[match.end():].strip()
            if remainder:
                windows.append(remainder)
            elif index + 1 < len(lines):
                windows.append(lines[index + 1])
    return "\n".join(windows)


def review_silverpalace_banners(engine, source):
    return review_official_source(
        engine, source["source_key"], "silverpalace-banner-v1",
        "自动审核 · 白银之城官方公告", silverpalace_banner_candidates,
    )
