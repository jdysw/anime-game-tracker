import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, model_validator


class Candidate(BaseModel):
    key: str
    kind: Literal["launch", "version", "activity"]
    title: str
    starts_on: date
    ends_on: date | None

    @model_validator(mode="after")
    def check_range(self):
        if not self.title or self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("事件标题或日期无效")
        return self


ROW = re.compile(
    r"(?P<key>[a-zA-Z0-9_-]{1,100})\|(?P<kind>launch|version|activity)\|"
    r"(?P<title>[^|\n]+)\|(?P<starts>\d{4}-\d{2}-\d{2})\|"
    r"(?P<ends>\d{4}-\d{2}-\d{2})?"
)


def extract_candidates(body: str) -> list[Candidate]:
    candidates = []
    for line in body.splitlines():
        if not line.strip():
            continue
        match = ROW.fullmatch(line.strip())
        if not match:
            raise ValueError("结构化日程行格式无效")
        candidates.append(Candidate(
            key=match["key"],
            kind=match["kind"],
            title=match["title"].strip(),
            starts_on=match["starts"],
            ends_on=match["ends"] or None,
        ))
    if len({item.key for item in candidates}) != len(candidates):
        raise ValueError("公告事件标识重复")
    return candidates
