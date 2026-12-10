import inspect

from apps.api.calendar_visibility import activity_type
from apps.api.title_normalization import is_compliant_banner_title
from workers.cn_games_review import cn_official_candidates, re1999_official_candidates
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.endfield_review import endfield_candidates
from workers.genshin_review import genshin_candidates
from workers.mihoyo_review import official_candidates as mihoyo_candidates
from workers.ocr_recap_extract import nte_recap_activity_candidates, nte_recap_weapon_candidates, ocr_recap_candidates
from workers.official_review import review_official_source
from workers.promilia_review import promilia_candidates
from workers.silverpalace_banner_review import silverpalace_banner_candidates


def _silverpalace_candidates(title: str, body: str, versions=()):
    return silverpalace_banner_candidates(title, body) or cn_official_candidates(title, body, versions)


GAME_EXTRACTORS = {
    "starrail": mihoyo_candidates,
    "zzz": mihoyo_candidates,
    "genshin": genshin_candidates,
    "endfield": endfield_candidates,
    "promilia": promilia_candidates,
    "re1999": re1999_official_candidates,
    "silverpalace": _silverpalace_candidates,
}


def bilibili_dynamic_candidates(game_key: str, title: str, body: str, versions=(), *, observed_day=None):
    game = BILIBILI_DYNAMIC_SOURCES[game_key]["game"]
    extractor = GAME_EXTRACTORS.get(game_key, cn_official_candidates)
    params = inspect.signature(extractor).parameters
    kwargs = {"observed_day": observed_day} if "observed_day" in params else {}
    positional = [
        p for p in params.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    raw_candidates = (
        extractor(title, body, versions, **kwargs) if len(positional) >= 3 else extractor(title, body, **kwargs)
    )
    checked = []
    for candidate in raw_candidates:
        if (
            candidate.get("kind") == "activity"
            and candidate.get("start") is not None
            and activity_type(game, candidate["title"], candidate.get("title_quote") or "") == "banner"
            and not is_compliant_banner_title(candidate["title"], require_up_target=True)
        ):
            checked.append({
                "kind": candidate["kind"],
                "title": candidate["title"],
                "title_quote": candidate.get("title_quote") or title,
                "start": None,
                "end": None,
                "automation_note": "B站动态卡池标题缺少具体 UP 角色/武器信息，不符合卡池规范，转人工复核。",
            })
        else:
            checked.append(candidate)
    return checked


def run_bilibili_dynamics_review(engine, game_key: str):
    source = BILIBILI_DYNAMIC_SOURCES[game_key]
    def extract(title, body, versions=(), *, observed_day=None):
        return bilibili_dynamic_candidates(game_key, title, body, versions, observed_day=observed_day)

    def ocr_extract(title, body, versions=(), *, observed_day=None):
        recap = ocr_recap_candidates(game_key, title, body, versions, observed_day=observed_day)
        if recap:
            return recap
        return bilibili_dynamic_candidates(game_key, title, body, versions, observed_day=observed_day)

    text_review = review_official_source(
        engine,
        source["source_key"],
        "bilibili-dynamic-v1",
        "自动审核 · B站动态 " + source["game"],
        extract, match_version_number=True, include_unrecognized_media=True,
    )
    ocr_review = review_official_source(
        engine, source["source_key"], "bilibili-dynamic-ocr-v1", "自动审核 · B站图片 " + source["game"],
        ocr_extract, match_version_number=True, use_ocr=True,
    )
    activities = (review_official_source(
        engine, source["source_key"], "bilibili-nte-activity-ocr-v1", "自动审核 · 异环官方长图活动",
        nte_recap_activity_candidates, use_ocr=True, ocr_fallback=False,
    ) if game_key == "nte" else {})
    weapons = (review_official_source(
        engine, source["source_key"], "bilibili-nte-weapon-ocr-v2", "自动审核 · 异环官方长图弧盘",
        nte_recap_weapon_candidates, use_ocr=True, ocr_fallback=False,
    ) if game_key == "nte" else {})
    return {key: text_review[key] + ocr_review[key] + activities.get(key, 0) + weapons.get(key, 0)
            for key in text_review}
