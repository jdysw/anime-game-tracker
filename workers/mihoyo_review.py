import re
from datetime import date, timedelta

from workers.collectors.mihoyo import MIHOYO_SOURCES
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

DAY_TIME = r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"
RANGE = re.compile(rf"^{DAY_TIME}{ZONE}\s*(?:-|~|～|—|至)\s*{DAY_TIME}{ZONE}[。.]?$")
START = re.compile(rf"^{DAY_TIME}{ZONE}(?:\s*开始(?:[，,]预计[^。]+)?)?[。.]?$")


def time_quotes(body, headings, *, inline=True):
    lines = body.splitlines()
    quotes = []
    for index, line in enumerate(lines):
        label = line.strip("■▌【】·● ")
        if label.rstrip("：:") in headings and index + 1 < len(lines):
            quotes.append(lines[index + 1])
        elif inline and label.partition("：")[0] in headings and "：" in label:
            quotes.append(label.partition("：")[2].strip())
    return list(dict.fromkeys(quotes))


def official_candidates(title, body):
    if "版本更新说明" in title or ("版本" in title and title.endswith("更新公告")):
        kind = "version"
        headings = {"更新时间", "更新开始时间", "更新维护时间"}
        quotes = time_quotes(body, headings, inline=False) or time_quotes(body, headings)
    elif any(marker in title for marker in ("活动说明", "活动：", "活动:", "限时频段", "活动跃迁")):
        kind = "activity"
        quotes = time_quotes(body, {"活动时间", "开放时间"})
    else:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告的时间依赖其他日程，或没有唯一的明确时间证据。",
    }
    if len(quotes) != 1 or re.search(r"延期至|时间调整为|取消本次活动", body):
        return [entry]
    quote = quotes[0]
    interval = RANGE.fullmatch(quote)
    start_only = START.fullmatch(quote) if kind == "version" else None
    if not interval and not start_only:
        return [entry]

    def point(fields):
        year, month, day, clock = fields
        return {"day": date(int(year), int(month), int(day)), "clock": clock,
                "quote": quote, "year_inferred": False}

    try:
        start = point((interval or start_only).groups()[:4])
        end = point(interval.groups()[4:]) if interval else None
        if end and end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return [entry]


def run_mihoyo_review(engine, game):
    source = MIHOYO_SOURCES[game]
    return review_official_source(
        engine, source["source_key"], "mihoyo-cn-official-v1",
        "自动审核 · " + source["game"], official_candidates,
    )
