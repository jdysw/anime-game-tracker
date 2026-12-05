import json
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class CommunityFeed:
    key: str
    name: str
    game: str
    url: str

    @property
    def source(self):
        return {
            "collector": "community_forecasts", "source_key": self.key, "source_name": self.name,
            "game": self.game, "source_url": self.url,
        }


TAPTAP = CommunityFeed(
    "community-nte-taptap", "TapTap 社区预测", "异环", "https://www.taptap.cn/moment/877650513565322972",
)
WUWA_BUILD = CommunityFeed(
    "community-wuwa-build", "WuWaBuild 社区预测", "鸣潮", "https://www.wuwabuild.com/banners",
)
FEEDS = {feed.key: feed for feed in (TAPTAP, WUWA_BUILD)}
SNAPSHOT_ID = "community-forecast-snapshot"


def read_forecast_snapshot(body):
    data = json.loads(body)
    if data.get("format") != 1 or not isinstance(data.get("rows"), list):
        raise ValueError("社区预测快照格式无效")
    keys = set()
    for row in data["rows"]:
        key = (row["id"], row["version"], row["phase"], row["kind"])
        if key in keys:
            raise ValueError("社区预测项目重复")
        keys.add(key)
        if row["kind"] not in {"banner", "version"} or not row["aliases"] or not row["evidence"].strip():
            raise ValueError("社区预测快照缺少类别或证据")
        if row.get("estimated_on"):
            date.fromisoformat(row["estimated_on"])
    return data["rows"]


def date_window(day: str):
    anchor = date.fromisoformat(day)
    return (anchor - timedelta(days=8)).isoformat(), (anchor + timedelta(days=28)).isoformat()
