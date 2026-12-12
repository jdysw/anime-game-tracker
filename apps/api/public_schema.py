from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel


class Evidence(BaseModel):
    id: int
    title: str
    url: str
    observed_at: datetime
    excerpt: str | None


class VersionRef(BaseModel):
    id: int
    title: str
    number: str | None


class Schedule(BaseModel):
    id: int
    title: str
    game: str
    kind: Literal["launch", "version", "livestream", "banner", "activity"]
    starts_on: date
    ends_on: date | None
    starts_at: datetime | None
    ends_at: datetime | None
    active: bool
    evidence: Evidence
    source: str
    icon_url: str | None
    version: VersionRef | None
    version_phase: str | None
    activity_type: Literal["banner", "other"] | None
    pool_type: Literal["role", "weapon", "chronicled"] | None
    banner_phase: Literal["上半", "下半", "同期"] | None = None
    end_hint: str | None = None
    is_major_version: bool = False
    version_ends_on: date | None = None
    version_ends_estimated: bool = False
