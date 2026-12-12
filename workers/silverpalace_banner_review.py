import re
from datetime import datetime

from workers.cn_games_review import cn_official_candidates
from workers.official_review import review_official_source

BANNER_HEADING = re.compile(r"(?:限时(?:剧目|独白)\s*[「【][^」】\n]+[」】]|[「【][^」】\n]+[」】]\s*限时(?:剧目|独白))")
TIME_LABEL = re.compile(r"(?:活动|开放|破幕|卡池|剧目|独白)时间(?:】|\s*[：:])")


def silverpalace_banner_candidates(title, body):
    # Resolve relative openings only against an explicit launch in this notice.
    launch = set(re.findall(r"20\d{2}年\d{1,2}月\d{1,2}日全球同步开启公测", body))
    windows = list(re.finditer(
        r"【开放时间】\s*[◆◇]?\s*服务器开放后\s*[~～至]\s*"
        r"(20\d{2}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2})(?::\d{2})?", body,
    ))
    headings = list(BANNER_HEADING.finditer(title))
    if len(headings) == len(windows) == len(launch) == 1 and not BANNER_HEADING.search(body):
        quote = launch.pop()
        try:
            start = datetime.strptime(quote, "%Y年%m月%d日全球同步开启公测").date()
            end = datetime.strptime(windows[0][1], "%Y年%m月%d日 %H:%M")
        except ValueError:
            return []
        item = "角色" if "限时剧目" in headings[0][0] else "动机"
        targets = set(re.findall(rf"限定5星{item}「([^」\n]{{1,40}})」限时登场", body))
        if len(targets) == 1 and 0 <= (end.date() - start).days <= 90:
            return [dict(kind="activity", title=headings[0][0] + " · " + targets.pop(), title_quote=headings[0][0],
                         start=dict(day=start.isoformat(), clock=None, year_inferred=False, quote=quote),
                         end=dict(day=end.date().isoformat(), clock=end.strftime("%H:%M"),
                                  year_inferred=False, quote=windows[0][0]))]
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
