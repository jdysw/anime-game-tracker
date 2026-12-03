from datetime import date
from types import SimpleNamespace

from workers.collectors.launch_calendar import parse_launch_leads
from workers.launch_review import allow_launch_update, launch_candidates
from workers.tasks import scheduled_collections


def test_discovers_launch_leads_without_treating_test_as_a_release():
    page = """
    <div class="g-left"><a href="//m.3839.com/a/182782.htm">
    <div class="g-name"><em>白银之城(官服)-12月14日上线</em></div>
    <div class="g-info"><i class="score">8.1</i>公测定档12月14日</div></a></div>
    <div class="g-left"><a href="/a/222222.htm">
    <div class="g-name"><em>二次元新游测试服</em></div>
    <div class="g-info">12月14日正式上线，限量删档测试</div></a></div>
    """
    lead, = parse_launch_leads(page)
    assert lead["game_id"] == "182782"
    assert lead["hint"] == "公测定档12月14日"
    assert set(scheduled_collections(0, launch_discovery_interval=21600, silverpalace_interval=1800)) == {
        "launch-discovery-cn-archive", "silverpalace-cn-launch-archive",
    }


def test_launch_date_is_extracted_from_official_body_with_optional_clock():
    samples = [
        ("白银之城", "2026-11-28 11:00\n《白银之城》公测前瞻特别节目，将于2026年12月5日19:00播出。\n"
         "《白银之城》全球公测正式定档2026年12月14日！", "2026-12-14", None),
        ("明日方舟：终末地", "2026-01-20 04:00\n预下载现已开启。\n"
         "《明日方舟：终末地》全球公测将于2026年1月22日 11:00 （UTC+8）多平台同步开启。", "2026-01-22", "11:00"),
        ("异环", "2026-04-21 12:00\n《异环》将于4月23日10:00全平台上线！\n"
         "《异环》公测将于4月23日10:00正式开启。", "2026-04-23", "10:00"),
    ]
    for game, body, expected_day, expected_clock in samples:
        release, = launch_candidates(game, "预下载现已开启", body)
        assert (release["start"]["day"], release["start"]["clock"]) == (expected_day, expected_clock)
    assert launch_candidates("异环", "测试", "2026-04-21 12:00\n《异环》将于4月23日10:00公测，限量删档。") == []


def test_launch_update_requires_explicit_correction_when_date_conflicts():
    event = SimpleNamespace(starts_on=date(2026, 12, 14), starts_at=None)
    entry, = launch_candidates("白银之城", "", "《白银之城》全球公测定档2026年12月15日。")
    assert not allow_launch_update(event, entry)
    changed, = launch_candidates("白银之城", "", "《白银之城》全球公测延期至2026年12月15日。")
    assert allow_launch_update(event, changed)
