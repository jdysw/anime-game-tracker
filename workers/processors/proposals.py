import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, model_validator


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


def locate_date(value: LocalDateTime, body: str, title: str, near: int | None, *, ocr_text="", anchored_events=None):
    evidence = locate_quote(value.quote, body, title, near=near, ocr_text=ocr_text)
    if value.anchored_event_id is not None:
        anchored_day = (anchored_events or {}).get(value.anchored_event_id)
        if anchored_day != value.day or "版本更新后" not in value.quote:
            raise ValueError("版本锚定日期与已发布版本事件或公告引文不符")
        return evidence
    month = f"0?{value.day.month}" if value.day.month < 10 else str(value.day.month)
    day = f"0?{value.day.day}" if value.day.day < 10 else str(value.day.day)
    match = re.search(
        rf"(?<!\d)(?:(\d{{4}})\s*[-/年]\s*)?{month}\s*[-/月]\s*{day}(?!\d)\s*日?",
        value.quote,
    )
    if not match or (match[1] and int(match[1]) != value.day.year):
        raise ValueError("日期与公告引文不符")
    if not value.year_inferred and match[1] is None:
        raise ValueError("年份应标记为推断")
    if value.clock:
        hour, minute = value.clock.split(":")
        hours = f"0?{hour[1]}" if hour.startswith("0") else hour
        if not re.search(
            rf"(?<!\d){hours}[:：]{minute}(?![\d:：])", value.quote,
        ):
            raise ValueError("时刻与公告引文不符")
    return evidence


def ground_proposals(proposals: Proposals, body: str, title: str, *, ocr_text="", anchored_events=None) -> list[dict]:
    candidates = []
    for event in proposals.events:
        candidate = event.model_dump(mode="json")
        title_evidence = locate_quote(event.title_quote, body, title, allow_title=True, ocr_text=ocr_text)
        candidate["title_evidence"] = title_evidence
        near = title_evidence["offset"] if title_evidence["field"] in ("body", "ocr_text") else None
        if event.start:
            candidate["start"]["evidence"] = locate_date(
                event.start, body, title, near, ocr_text=ocr_text, anchored_events=anchored_events,
            )
        if event.end:
            candidate["end"]["evidence"] = locate_date(
                event.end, body, title, near, ocr_text=ocr_text, anchored_events=anchored_events,
            )
        candidates.append(candidate)
    return candidates
