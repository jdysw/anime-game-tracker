from workers.collectors.bilibili_livestreams import parse_bilibili_reservations
from workers.livestream_review import livestream_candidates
from workers.tasks import scheduled_collections


def test_bilibili_livestream_reservation_parsing_and_review():
    payload = {
        "code": 0,
        "data": [
            {
                "sid": 5906692,
                "name": "直播预约：原神7.3版本前瞻特别节目",
                "total": 172647,
                "stime": 1796182702,
                "etime": 1796387700,
                "live_plan_start_time": 1796385600,  # 2026-12-04 20:00 Asia/Shanghai
                "type": 2,
            },
            {
                "sid": 9999999,
                "name": "非直播动态预约",
                "live_plan_start_time": 1796385600,
                "type": 1,
            },
        ],
    }
    items = parse_bilibili_reservations("原神", 401742377, payload)
    assert len(items) == 1
    assert items[0].external_id == "401742377-5906692"
    assert items[0].title == "原神7.3版本前瞻特别节目"
    assert "开播时间：2026-12-04 20:00（北京时间）" in items[0].body
    assert "游戏：原神" in items[0].body

    cands = livestream_candidates(items[0].title, items[0].body)
    assert len(cands) == 1
    assert (cands[0]["kind"], cands[0]["start"]["day"], cands[0]["start"]["clock"]) == (
        "livestream", "2026-12-04", "20:00",
    )
    assert "bilibili-cn-livestreams-archive" in scheduled_collections(0, bilibili_livestreams_interval=1800)
