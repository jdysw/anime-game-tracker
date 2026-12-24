import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

DATE_PART = r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?"
TIME_PART = r"(?:(\d{1,2})[:：]([0-5]\d)|(?:开服后|版本更新后|维护后))"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"
OBSERVE_RANGE = re.compile(
    rf"{DATE_PART}\s*{TIME_PART}{ZONE}\s*(?:-|~|～|—|至)\s*{DATE_PART}\s*(\d{{1,2}})[:：]([0-5]\d){ZONE}"
)
FIVE_STAR_LINE = re.compile(
    r"^[^\n]*(?:限定五星(?:角色|灵子|武器)|五星(?:角色|灵子))[^\n]*「([^」]+)」[^\n]*$",
    re.MULTILINE,
)
NAME_EXTRACT = re.compile(r"(?:限定五星(?:角色|灵子|武器)|五星(?:角色|灵子))「([^」]+)」")


def _clean_name(raw: str) -> str:
    return re.sub(r"[（(][^）)]*[）)]", "", raw).strip()


def promilia_candidates(title: str, body: str):
    if not (
        any(k in title for k in ("弦定观测", "羁点观测", "版本更新", "公测", "活动"))
        or "活动时间" in body
    ):
        return []
    kind = "version" if "版本更新" in title else "launch" if "公测" in title else "activity"
    match = OBSERVE_RANGE.search(body)
    if not match:
        return []
    quote = match.group(0)
    y1, m1, d1, h1, mi1, y2, m2, d2, h2, mi2 = match.groups()
    try:
        start_day = date(int(y1), int(m1), int(d1))
        end_day = date(int(y2), int(m2), int(d2))
    except ValueError:
        return []
    if end_day < start_day or end_day - start_day > timedelta(days=120):
        return []

    event_title = title
    title_quote = title
    if "观测" in title:
        names = list(dict.fromkeys(_clean_name(raw) for raw in NAME_EXTRACT.findall(body) if _clean_name(raw)))
        if names:
            event_title = f"{title} · {' / '.join(names)}"
        line_match = FIVE_STAR_LINE.search(body)
        if line_match and len(line_match.group(0).strip()) <= 400:
            title_quote = line_match.group(0).strip()

    data = {
        "kind": kind,
        "title": event_title,
        "title_quote": title_quote,
        "start": {
            "day": start_day,
            "clock": f"{int(h1):02d}:{mi1}" if h1 and mi1 else None,
            "quote": quote,
            "year_inferred": False,
        },
        "end": {
            "day": end_day,
            "clock": f"{int(h2):02d}:{mi2}",
            "quote": quote,
            "year_inferred": False,
        },
    }
    try:
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return []


def run_promilia_review(engine):
    return review_official_source(
        engine,
        "promilia-cn",
        "promilia-official-v1",
        "自动审核 · 蓝色星原：旅谣",
        promilia_candidates,
        match_version_number=True,
    )
