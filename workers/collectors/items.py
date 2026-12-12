from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel


class CollectedAnnouncement(BaseModel):
    external_id: str
    title: str
    url: str
    body: str
    content_kind: Literal["rss_summary", "official_article", "official_media"] = "rss_summary"


@dataclass
class CollectionResult:
    items: list[CollectedAnnouncement] = field(default_factory=list)
    components: dict[str, str] = field(default_factory=dict)
    fetched: int = 0

    def summary(self):
        return {"components": self.components, "fetched": self.fetched, "parsed": len(self.items)}
