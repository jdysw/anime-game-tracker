import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

GC_RANGE = re.compile(
    r"^(?:卡池时间|活动时间)：(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) ~ (\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$",
    re.MULTILINE,
)


def gacha_core_candidates(title: str, body: str):
    match = GC_RANGE.search(body)
    if not match:
        return []
    line = match.group(0)
    y1, m1, d1, h1, mi1, y2, m2, d2, h2, mi2 = match.groups()
    try:
        start_day = date(int(y1), int(m1), int(d1))
        end_day = date(int(y2), int(m2), int(d2))
    except ValueError:
        return []
    if end_day < start_day or end_day - start_day > timedelta(days=120):
        return []
    up_line = next((row.strip() for row in body.splitlines() if row.strip().startswith("UP角色：")), None)
    data = {
        "kind": "activity",
        "title": title,
        "title_quote": up_line if up_line else title,
        "start": {"day": start_day, "clock": f"{h1}:{mi1}", "quote": line, "year_inferred": False},
        "end": {"day": end_day, "clock": f"{h2}:{mi2}", "quote": line, "year_inferred": False},
    }
    try:
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return []


def run_gacha_core_review(engine):
    return review_official_source(
        engine,
        "gacha-core-cn",
        "gacha-core-v1",
        "自动审核 · gacha-calendar-core",
        gacha_core_candidates,
    )
