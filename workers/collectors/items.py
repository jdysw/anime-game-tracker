from typing import Literal

from pydantic import BaseModel


class CollectedAnnouncement(BaseModel):
    external_id: str
    title: str
    url: str
    body: str
    content_kind: Literal["rss_summary", "official_article", "official_media"] = "rss_summary"
