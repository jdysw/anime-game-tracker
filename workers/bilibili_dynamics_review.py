from workers.cn_games_review import cn_official_candidates
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.official_review import review_official_source


def run_bilibili_dynamics_review(engine, game_key: str):
    source = BILIBILI_DYNAMIC_SOURCES[game_key]
    return review_official_source(
        engine,
        source["source_key"],
        "bilibili-dynamic-v1",
        "自动审核 · B站动态 " + source["game"],
        cn_official_candidates,
        match_version_number=True,
    )
