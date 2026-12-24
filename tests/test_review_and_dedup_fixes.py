from datetime import date

from apps.api.admin import CandidateDecision
from apps.api.title_normalization import normalize_event_title
from workers.cn_games_review import cn_official_candidates
from workers.collectors.bilibili_dynamics import parse_bilibili_dynamics
from workers.ffxiv_review import ffxiv_candidates
from workers.promilia_review import promilia_candidates
from workers.publishers.event_matching import _r1999_identity


class _DummyRevision:
    def __init__(self, body=""):
        self.body = body


def test_candidate_decision_accepts_distinct_title_and_kind():
    decision = CandidateDecision(
        fingerprint="a" * 64,
        status="approved",
        reason="独立活动",
        distinct=True,
        title="「二相乐园游梦记」",
        kind="activity",
    )
    assert decision.distinct is True
    assert decision.title == "「二相乐园游梦记」"
    assert decision.kind == "activity"


def test_banner_title_deduplicates_rerun_target():
    got = normalize_event_title(
        "崩坏：星穹铁道",
        "activity",
        "「晴音和鸣」角色活动跃迁 · 知更鸟·晴歌（复刻） / 知更鸟·晴歌",
    )
    assert got == "「晴音和鸣」角色活动跃迁 · 知更鸟·晴歌（复刻）"


def test_r1999_identity_normalizes_promo_prefix_and_suffix():
    rev = _DummyRevision()
    a = _r1999_identity("寻找七角雪", rev)
    b = _r1999_identity("限时活动「寻找七角雪」即将开始", rev)
    c = _r1999_identity("限时活动「寻找七角雪」即将开始，每日登录参与活动即可获得奖励", rev)
    assert a == b == c == ("other", False, "寻找七角雪")


def test_wuwa_subactivity_does_not_split_banners_from_version_body():
    body = (
        "✦全新角色✦\n5星共鸣者「安娜」\n※可通过[沉溺猩红夜色]角色活动唤取获得。\n"
        "5星武器「魇欲」\n※可通过「魇欲」武器活动唤取获得。\n"
        "【活动时间】2026年12月31日04:00 ~ 2027年1月14日03:59（服务器时间）\n"
    )
    schedule = "2026年12月31日04:00 ~ 2027年1月14日03:59（服务器时间）"
    cands = cn_official_candidates("「新联邦·启幕邀约」活动", body, schedule_text=schedule, kind="activity")
    assert len(cands) == 1
    assert cands[0]["title"] == "「新联邦·启幕邀约」活动"


def test_bilibili_dynamics_filters_footer_and_non_schedule_posts():
    payload = {
        "code": 0,
        "data": {
            "items": [
                {
                    "id_str": "1001",
                    "type": "DYNAMIC_TYPE_DRAW",
                    "modules": {
                        "module_author": {"pub_ts": 1798000000},
                        "module_dynamic": {
                            "major": {
                                "opus": {
                                    "title": "✦ 奇波图鉴 | 绒心布里尼 ✦",
                                    "summary": {
                                        "text": "可爱的粉色奇波。\n———————————\n《蓝色星原：旅谣》正式公测！"
                                    },
                                    "pics": [{"url": "https://i0.hdslb.com/bfs/new_dyn/a.jpg", "width": 800, "height": 800}],
                                }
                            }
                        },
                    },
                },
                {
                    "id_str": "1002",
                    "type": "DYNAMIC_TYPE_DRAW",
                    "modules": {
                        "module_author": {"pub_ts": 1798000000},
                        "module_dynamic": {
                            "major": {
                                "opus": {
                                    "title": "活动音乐专辑《星空剧场4》即将上线",
                                    "summary": {"text": "全新活动音乐专辑即将上线"},
                                    "pics": [{"url": "https://i0.hdslb.com/bfs/new_dyn/b.jpg", "width": 800, "height": 800}],
                                }
                            }
                        },
                    },
                },
            ]
        },
    }
    assert parse_bilibili_dynamics(payload) == []


def test_promilia_activity_without_activity_in_title():
    body = "发布日期：2026-12-22\n▶ 活动时间\n2026年12月24日 04:00（UTC+8） - 2027年1月5日 03:59（UTC+8）\n"
    cands = promilia_candidates("亲爱的星临者，「栗栗花的大计划」即将开启。", body)
    assert len(cands) == 1
    assert cands[0]["start"]["day"] == "2026-12-24"
    assert cands[0]["end"]["day"] == "2027-01-05"


def test_ffxiv_now_to_end_range():
    body = "发布日期：2026/12/18 16:54:19\n活动时间：即日起至2027年1月11日22:59\n"
    cands = ffxiv_candidates("《银海之天舟》性能测试软件截图活动现已开启！", body)
    assert len(cands) == 1
    assert cands[0]["start"]["day"] == "2026-12-18"
    assert cands[0]["end"]["day"] == "2027-01-11"
    assert cands[0]["end"]["clock"] == "22:59"
