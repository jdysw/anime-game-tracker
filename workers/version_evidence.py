import re
from datetime import date

from apps.api.version_evidence import ACTIVITY_WORDS, NUMBER, PHASE, version_number, version_phase
from workers.processors.proposals import Proposals, ground_proposals

PHASE_TIME = re.compile(
    r"(?m)^[✦■▌【〓 ]*(?:开启时间|阶段开启时间|下半开启时间|上线时间)[】〓：: ]*"
    r"(?:\n[ \t]*)?(?P<quote>(?P<year>20\d{2})[年/-](?P<month>\d{1,2})[月/-](?P<day>\d{1,2})日?\s*"
    r"(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d))(?:\s*[（(](?:UTC\s*\+\s*8|北京时间)[）)])?[。 ]*$"
)


def phase_candidates(title, body):
    if not version_phase(title) or not version_number(title):
        return None
    entry = {"kind": "version", "title": title, "title_quote": title, "start": None, "end": None}
    matches = list(PHASE_TIME.finditer(body))
    if len(matches) != 1 or re.search(r"延期至|时间调整为|取消(?:本次|该)阶段", body):
        return [entry]
    match = matches[0]
    try:
        entry["start"] = {
            "day": date(int(match["year"]), int(match["month"]), int(match["day"])),
            "clock": f'{int(match["hour"]):02}:{match["minute"]}',
            "quote": match["quote"], "year_inferred": False,
        }
        return ground_proposals(Proposals.model_validate({"events": [entry]}), body, title)
    except ValueError:
        return [{**entry, "start": None}]
