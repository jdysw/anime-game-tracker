import re
from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationInfo, model_validator

DATE_TOKEN = re.compile(r"(?<!\d)(?<!\d[:：])(?:(\d{4})\s*[-/年]\s*)?(\d{1,2})\s*[-/月]\s*(\d{1,2})(?!\d|[:：]\d)\s*日?")
CLOCK_TOKEN = re.compile(r"(?<![\d:：])([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)(?:[:：][0-5]\d)?")
CLOCK_RANGE = re.compile(r"\s*(?:[-~～—–]|至|到)\s*")
PUBLICATION_DATE = re.compile(r"^(?:发布日期|发布时间)\s*[：:]\s*(\d{4}-\d{2}-\d{2})(?:$|\s)", re.MULTILINE)
ARCHIVED_PUBLICATION_DATE = re.compile(r"\A(\d{4}-\d{2}-\d{2}) \d{2}:\d{2}(?:\n|$)")
ARKNIGHTS_SIGNATURE_DATE = re.compile(
    r"(?m)^[【〖]明日方舟[】〗]运营组\s*\n(20\d{2})年(\d{1,2})月(\d{1,2})日\s*$"
)


def announcement_reference_day(body: str, observed_at: str) -> date:
    published = PUBLICATION_DATE.search(body) or ARCHIVED_PUBLICATION_DATE.match(body)
    if published:
        return date.fromisoformat(published[1])
    if signed := ARKNIGHTS_SIGNATURE_DATE.search(body):
        try:
            return date(*map(int, signed.groups()))
        except ValueError:
            pass
    if len(observed_at) == 10:
        return date.fromisoformat(observed_at)
    moment = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ZoneInfo("Asia/Shanghai")).date()


def _inferred_date(reference: date, month: int, day: int) -> date | None:
    options = []
    for year in (reference.year - 1, reference.year, reference.year + 1):
        try:
            options.append(date(year, month, day))
        except ValueError:
            continue
    return min(options, key=lambda option: abs(option - reference), default=None)


class LocalDateTime(BaseModel):
    day: date
    clock: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    year_inferred: bool
    quote: str = Field(min_length=1, max_length=400)
    anchored_event_id: int | None = Field(default=None, gt=0)

class Proposal(BaseModel):
    kind: Literal["launch", "version", "activity", "livestream"]
    title: str = Field(min_length=1, max_length=200)
    title_quote: str = Field(min_length=1, max_length=400)
    start: LocalDateTime | None
    end: LocalDateTime | None

    @model_validator(mode="after")
    def check_dates(self):
        if self.start and self.end:
            if self.start.day > self.end.day:
                raise ValueError("结束日期早于开始日期")
            if self.start.day == self.end.day and self.start.clock and self.end.clock:
                if self.start.clock > self.end.clock:
                    raise ValueError("同一天的结束时间早于开始时间")
        return self


class Proposals(BaseModel):
    events: list[Proposal] = Field(max_length=30)

    @model_validator(mode="after")
    def check_source(self, info: ValidationInfo):
        context = info.context or {}
        if "announcement_body" in context:
            ground_proposals(
                self,
                context["announcement_body"],
                context["announcement_title"],
                ocr_text=context.get("ocr_text") or "",
                anchored_events=context.get("anchored_events"),
                reference_day=context.get("reference_day"),
            )
        return self


def locate_quote(quote, body, title, *, allow_title=False, near=None, ocr_text=""):
    if not quote.strip():
        raise ValueError("证据为空")
    offset = body.find(quote)
    if offset >= 0:
        if near is not None:
            matches = re.finditer(re.escape(quote), body)
            offset = min((match.start() for match in matches), key=lambda index: abs(index - near))
        return {"field": "body", "offset": offset, "length": len(quote)}
    if ocr_text and (offset := ocr_text.find(quote)) >= 0:
        if near is not None:
            matches = re.finditer(re.escape(quote), ocr_text)
            offset = min((match.start() for match in matches), key=lambda index: abs(index - near))
        return {"field": "ocr_text", "offset": offset, "length": len(quote)}
    if allow_title and (offset := title.find(quote)) >= 0:
        return {"field": "title", "offset": offset, "length": len(quote)}
    raise ValueError("候选证据无法在对应公告快照中定位")


def locate_date(value: LocalDateTime, body: str, title: str, near: int | None, *, ocr_text="", anchored_events=None,
                reference_day=None, range_end=False, program_name=None):
    evidence = locate_quote(value.quote, body, title, near=near, ocr_text=ocr_text)
    if value.anchored_event_id is not None:
        anchored_day = (anchored_events or {}).get(value.anchored_event_id)
        if anchored_day != value.day or "版本更新后" not in value.quote:
            raise ValueError("版本锚定日期与已发布版本事件或公告引文不符")
        return evidence
    dates = list(DATE_TOKEN.finditer(value.quote))
    for index, match in enumerate(dates):
        year, month, day = match.groups()
        if (int(month), int(day)) != (value.day.month, value.day.day):
            continue
        if year and int(year) != value.day.year:
            continue
        if not year and (not value.year_inferred or (
            reference_day is not None and _inferred_date(reference_day, int(month), int(day)) != value.day
        )):
            continue
        if not value.clock:
            return evidence
        boundary = dates[index + 1].start() if index + 1 < len(dates) else len(value.quote)
        date_text = value.quote[match.end():boundary]
        segment = re.split(r"[。；！？\n]", date_text, maxsplit=1)[0]
        if program_name and not CLOCK_TOKEN.search(segment):
            # A programme table supplies its date in the heading and identifies each timed row by name.
            rows = [line for line in date_text.splitlines()[1:]
                    if CLOCK_TOKEN.match(line.strip()) and line.rstrip().endswith(program_name)]
            if len(rows) == 1:
                segment = rows[0]
        first = CLOCK_TOKEN.search(segment)
        if first is None:
            continue
        separator = CLOCK_RANGE.match(segment, first.end()) if range_end else None
        clock = CLOCK_TOKEN.match(segment, separator.end()) if separator else first
        if clock and f"{int(clock[1]):02d}:{clock[2]}" == value.clock:
            return evidence
    raise ValueError("日期、年份或时刻与对应公告引文不符")


def ground_proposals(proposals: Proposals, body: str, title: str, *, ocr_text="", anchored_events=None,
                     reference_day=None) -> list[dict]:
    candidates = []
    for event in proposals.events:
        candidate = event.model_dump(mode="json")
        title_evidence = locate_quote(event.title_quote, body, title, allow_title=True, ocr_text=ocr_text)
        candidate["title_evidence"] = title_evidence
        near = title_evidence["offset"] if title_evidence["field"] in ("body", "ocr_text") else None
        if event.start:
            candidate["start"]["evidence"] = locate_date(
                event.start, body, title, near, ocr_text=ocr_text, anchored_events=anchored_events,
                reference_day=reference_day,
                program_name=event.title_quote if event.kind == "livestream" else None,
            )
        if event.end:
            candidate["end"]["evidence"] = locate_date(
                event.end, body, title, near, ocr_text=ocr_text, anchored_events=anchored_events,
                reference_day=event.start.day if event.start else reference_day, range_end=True,
                program_name=event.title_quote if event.kind == "livestream" else None,
            )
        candidates.append(candidate)
    return candidates
