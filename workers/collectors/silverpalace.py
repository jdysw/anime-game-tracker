from workers.collectors.re1999_weibo import read_official_weibo
from workers.launch_review import CORRECTION, launch_candidates
from workers.silverpalace_banner_review import silverpalace_banner_candidates

CERTIFICATION = "《白银之城》Silver Palace官方微博"
SILVERPALACE_SOURCE = {
    "collector": "silverpalace_launch",
    "source_key": "silverpalace-cn-launch",
    "source_name": "白银之城官方微博",
    "game": "白银之城",
    "source_url": "https://www.sina.cn/media/7990892429",
}


async def read_silverpalace_launch(*, skipped_articles=None):
    source = SILVERPALACE_SOURCE
    options_for_reader = {"skipped_articles": skipped_articles} if skipped_articles is not None else {}
    rows = await read_official_weibo(source["source_url"], CERTIFICATION, limit=12, **options_for_reader)
    options = []
    banners = []
    for row in rows:
        if silverpalace_banner_candidates(row.title, row.body):
            banners.append(row)
        candidates = launch_candidates(source["game"], row.title, row.body)
        if candidates:
            options.append((row, candidates[0]))
    if not options:
        return banners
    latest, newest = max(options, key=lambda option: option[0].body.splitlines()[0])
    if newest["start"] and not CORRECTION.search(newest["start"]["quote"]):
        # Keep a dated official announcement ahead of newer posts repeating the same date.
        same_day = [
            (row, candidate["start"]) for row, candidate in options
            if candidate["start"] and candidate["start"]["day"] == newest["start"]["day"]
        ]
        latest, _ = max(same_day, key=lambda option: (
            option[1]["clock"] is not None,
            bool(CORRECTION.search(option[1]["quote"])),
            "公测定档" in option[0].title,
            option[0].url,
        ))
    return [latest.model_copy(update={"external_id": "cn-public-launch"}),
            *(row for row in banners if row.external_id != latest.external_id)]
