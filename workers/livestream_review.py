import re
from datetime import date

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

EXTRACTOR = "bilibili-livestream-v1"
REVIEWER = "自动审核 · B站直播预约"
TIME_LINE = re.compile(r"^开播时间：(\d{4})-(\d{2})-(\d{2})\s+((?:[01]\d|2[0-3]):[0-5]\d)（北京时间）$")


def livestream_candidates(title: str, body: str):
    for line in body.splitlines():
        match = TIME_LINE.fullmatch(line.strip())
        if not match:
            continue
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        clock = match.group(4)
        quote = line.strip()
        data = {
            "kind": "livestream",
            "title": title,
            "title_quote": title,
            "start": {
                "day": day,
                "clock": clock,
                "year_inferred": False,
                "quote": quote,
            },
            "end": None,
        }
        try:
            return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
        except ValueError:
            return []
    return []


def run_bilibili_livestream_review(engine):
    return review_official_source(engine, "bilibili-cn-livestreams", EXTRACTOR, REVIEWER, livestream_candidates)
