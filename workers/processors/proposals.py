import re
from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class LocalDateTime(BaseModel):
    day: date
    clock: time | None = None
    year_inferred: bool
    quote: str = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def check_local_clock(self):
        if self.clock is not None and self.clock.tzinfo is not None:
            raise ValueError("使用不带时区偏移的北京时间")
        return self


class Proposal(BaseModel):
    kind: Literal["launch", "version", "activity"]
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


def locate_quote(quote, body, title, *, allow_title=False, near=None):
    if not quote.strip():
        raise ValueError("证据为空")
    offset = body.find(quote)
    if offset >= 0:
        if near is not None:
            matches = re.finditer(re.escape(quote), body)
            offset = min((match.start() for match in matches), key=lambda index: abs(index - near))
        return {"field": "body", "offset": offset, "length": len(quote)}
    if allow_title and (offset := title.find(quote)) >= 0:
        return {"field": "title", "offset": offset, "length": len(quote)}
    raise ValueError("候选证据无法在对应公告快照中定位")


def locate_date(value: LocalDateTime, body: str, title: str, near: int | None):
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
        hour = f"0?{value.clock.hour}" if value.clock.hour < 10 else str(value.clock.hour)
        if value.clock.second or value.clock.microsecond or not re.search(
            rf"(?<!\d){hour}[:：]{value.clock.minute:02d}(?![\d:：])", value.quote,
        ):
            raise ValueError("时刻与公告引文不符")
    return locate_quote(value.quote, body, title, near=near)


def ground_proposals(proposals: Proposals, body: str, title: str) -> list[dict]:
    candidates = []
    for event in proposals.events:
        candidate = event.model_dump(mode="json")
        title_evidence = locate_quote(event.title_quote, body, title, allow_title=True)
        candidate["title_evidence"] = title_evidence
        near = title_evidence["offset"] if title_evidence["field"] == "body" else None
        if event.start:
            candidate["start"]["evidence"] = locate_date(event.start, body, title, near)
        if event.end:
            candidate["end"]["evidence"] = locate_date(event.end, body, title, near)
        candidates.append(candidate)
    return candidates
