import re
from datetime import date, timedelta

from workers.collectors.sra import SRA_SOURCES
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

SRA_RANGE = re.compile(
    r"^(?:版本时间|卡池时间|活动时间)：(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) ~ (\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$",
    re.MULTILINE,
)


def sra_candidates(title: str, body: str):
    match = SRA_RANGE.search(body)
    if not match:
        return []
    line = match.group(0)
    y1, m1, d1, h1, mi1, y2, m2, d2, h2, mi2 = match.groups()
    try:
        start_day = date(int(y1), int(m1), int(d1))
        end_day = date(int(y2), int(m2), int(d2))
    except ValueError:
        return []
    if end_day < start_day or end_day - start_day > timedelta(days=180):
        return []

    kind = "version" if line.startswith("版本时间：") else "activity"
    up_line = next((row.strip() for row in body.splitlines() if row.strip().startswith("UP角色：")), None)
    title_quote = up_line if up_line else title
    data = {
        "kind": kind,
        "title": title,
        "title_quote": title_quote,
        "start": {"day": start_day, "clock": f"{h1}:{mi1}", "quote": line, "year_inferred": False},
        "end": None if kind == "version" else {"day": end_day, "clock": f"{h2}:{mi2}", "quote": line, "year_inferred": False},
    }
    try:
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return []


def run_sra_review(engine, game_id: str):
    source = SRA_SOURCES[game_id]
    return review_official_source(
        engine,
        source["source_key"],
        "sra-public-api-v1",
        "自动审核 · SRA " + source["game"],
        sra_candidates,
        match_version_number=True,
    )
