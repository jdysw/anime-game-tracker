import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

EXTRACTOR = "endfield-official-v1"
DAY_TIME = r"(\d{4})/(\d{1,2})/(\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
WINDOW = re.compile(rf"^{DAY_TIME}\s*(?:-|~|至)\s*{DAY_TIME}\s*[（(]UTC\s*\+\s*8[）)]$")
REVIEWER = "自动审核 · 终末地"


def endfield_candidates(title, body):
    lines = body.splitlines()
    if "版本更新说明" in title:
        kind = "version"
        windows = [lines[index + 1] for index, line in enumerate(lines[:-1])
                   if line.lstrip("■ ").rstrip("：:") == "更新维护时间"]
    elif "特许寻访说明" in title:
        kind = "activity"
        windows = [line.lstrip("· ").removeprefix("开放时间：") for line in lines
                   if line.lstrip("· ").startswith("开放时间：")]
    else:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未给出可直接核对的完整北京时间区间。",
    }
    if len(windows) != 1 or re.search(r"延期至|时间调整为|取消(?:本次|该)活动", body):
        return [entry]
    quote = windows[0]
    match = WINDOW.fullmatch(quote)
    if not match:
        return [entry]
    try:
        def point(fields):
            year, month, day, clock = fields
            return {"day": date(int(year), int(month), int(day)), "clock": clock,
                    "year_inferred": False, "quote": quote}

        start, end = point(match.groups()[:4]), point(match.groups()[4:])
        if end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return [entry]


def run_endfield_review(engine):
    return review_official_source(engine, "endfield-cn", EXTRACTOR, REVIEWER, endfield_candidates)
