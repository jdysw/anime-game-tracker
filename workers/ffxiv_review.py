import re
from datetime import date

from workers.cn_games_review import _infer_date, _pub_reference
from workers.collectors.ffxiv import FFXIV_SOURCE, announcement_kind
from workers.official_review import review_official_source
from workers.processors.proposals import LocalDateTime, Proposal, Proposals, ground_proposals
from workers.version_evidence import version_number

DAY = r"(?:20\d{2}年\s*)?\d{1,2}月\s*\d{1,2}日"
CLOCK = r"(?:[01]?\d|2[0-3])[:：][0-5]\d"
DATE_PARTS = re.compile(r"(?:(20\d{2})年\s*)?(\d{1,2})月\s*(\d{1,2})日")
TIME_RANGE = re.compile(
    rf"(?P<start>{DAY}(?:\s*{CLOCK})?)\s*(?:~|～|—|–|-|至)\s*"
    rf"(?P<end>{DAY}(?:\s*{CLOCK})?|{CLOCK})(?![\d:：])"
)
NOW_TO_END = re.compile(
    rf"即日起\s*(?:~|～|—|–|-|至)\s*(?P<end>{DAY}(?:\s*{CLOCK})?)(?![\d:：])"
)
RELEASE = re.compile(
    rf"(?P<version>\d+\.\d+\s*版本)\s*(?P<name>[「《『【][^」》』】\n]{{1,30}}[」》』】])?[^\n。]{{0,35}}?(?:将于|定于|于)?\s*"
    rf"(?P<date>{DAY}(?:\s*{CLOCK})?)\s*[，,]?\s*(?:正式)?(?:上线|开放|实装|更新)"
)
SOFT_VERSION_INFO = re.compile(r"专题站|情报公开")
GAME_PATCH = re.compile(r"^(?:[-・•]\s*)?(?:更新客户端版本至|游戏版本更新至|版本更新至)[^\n]+")
MAINTENANCE_TIME = re.compile(r"^(?:预计)?(?:更新)?维护时间\s*[:：]")
ACTIVITY_TIME = re.compile(r"^(?:[【〖] *)?(?:(?:本次|季节|联动)?活动(?:时间|期间)|开放时间|举办时间)")
LIVE_TIME = re.compile(r"^(?:[【〖] *)?(?:直播|转播|开播|播出|节目开始)(?:的)?时间\s*[】〗:： ]*")
LIVE_DATE = re.compile(rf"^(?:北京时间\s*[:：]?\s*)?(?P<date>{DAY}\s*{CLOCK})(?![\d:：])")
PROGRAM_DAY = re.compile(rf"^[·・•●\s]*(?P<day>{DAY})(?:[（(][^）)]+[）)])?$")
PROGRAM = re.compile(rf"^(?P<start>{CLOCK})\s*[-～~—–至]\s*(?P<end>{CLOCK})\s*(?P<name>[^|]+)")
HOLD = re.compile(r"取消(?:本次|该)(?:活动|直播|转播)|(?:直播|转播|活动|维护)时间(?:延期|调整)至")


def _point(text: str, quote: str, ref: date | None, same_day: LocalDateTime | None = None):
    match = DATE_PARTS.search(text)
    if match:
        year, month, day = match.groups()
        if year:
            value = date(int(year), int(month), int(day))
        elif ref:
            value = _infer_date(int(month), int(day), ref)
        else:
            raise ValueError("缺少年份证据")
    elif same_day:
        value = same_day.day
        year = None
    else:
        raise ValueError("缺少日期证据")
    clock = re.search(CLOCK, text)
    return LocalDateTime(day=value, clock=clock[0].replace("：", ":").zfill(5) if clock else None,
                         quote=quote, year_inferred=year is None)


def _ranges(lines, ref, *, pub_line: str | None = None):
    lines = list(lines)
    unique = {match[0]: match for line in lines for match in TIME_RANGE.finditer(line)}
    if len(unique) == 1:
        match, = unique.values()
        start = _point(match["start"], match[0], ref)
        end = _point(match["end"], match[0], start.day, start)
        return start, end
    if not unique and ref is not None and pub_line:
        now_matches = {match[0]: match for line in lines for match in NOW_TO_END.finditer(line)}
        if len(now_matches) == 1:
            match, = now_matches.values()
            end = _point(match["end"], match[0], ref)
            pub_clock = re.search(CLOCK, pub_line)
            start = LocalDateTime(
                day=ref,
                clock=pub_clock[0].replace("：", ":").zfill(5) if pub_clock else None,
                quote=pub_line[:400],
                year_inferred=False,
            )
            return start, end
    return None


def _timed_lines(lines, label):
    for index, line in enumerate(lines):
        if match := label.match(line):
            remainder = line[match.end():].strip(" ：:】〗")
            yield remainder or (lines[index + 1] if index + 1 < len(lines) else "")


def _live_programs(title, lines, body, ref):
    section = next((index for index, line in enumerate(lines) if line in {"转播内容", "转播节目单"}), None)
    if section is None or not re.search(r"(?:以下时间为|均为)北京时间", body):
        return []
    events = {}
    day = heading = None
    for index in range(section + 1, len(lines)):
        line = lines[index]
        if match := PROGRAM_DAY.fullmatch(line):
            day = match["day"]
            heading = index
        elif day and (match := PROGRAM.fullmatch(line)):
            time_quote = "\n".join(lines[heading:index + 1])
            if len(time_quote) > 400:
                continue
            start = _point(day + " " + match["start"], time_quote, ref)
            end = _point(day + " " + match["end"], time_quote, ref)
            name = match["name"].strip()
            if not name:
                continue
            key = (start.day, start.clock, name)
            events.setdefault(key, Proposal(
                kind="livestream", title=f"{title} · {name}"[:200], title_quote=name,
                start=start, end=end if end.clock >= start.clock else None,
            ))
    return list(events.values())


def ffxiv_candidates(title: str, body: str):
    kind = announcement_kind(title)
    if kind is None:
        return []
    entry = Proposal(kind=kind, title=title[:200], title_quote=title[:200], start=None, end=None)
    lines = body.splitlines()
    ref = _pub_reference(body) if body.startswith("发布日期：") else None
    try:
        if HOLD.search(body):
            return ground_proposals(Proposals(events=[entry]), body, title)
        if kind == "version":
            if match := RELEASE.search(body):
                ver_clean = re.sub(r"\s+", "", match["version"])
                if match["name"]:
                    entry.title = f"{ver_clean}「{match['name'][1:-1]}」"
                    entry.title_quote = match[0]
                else:
                    entry.title = f"{match['version']}更新"
                    entry.title_quote = match["version"]
                entry.start = _point(match["date"], match[0], ref)
            else:
                patch_lines = [line for line in lines if GAME_PATCH.match(line) and version_number(line)]
                numbers = {version_number(line) for line in patch_lines}
                if len(numbers) == 1:
                    entry.title = f"{numbers.pop()}版本更新（预计）"
                    entry.title_quote = patch_lines[0]
                    if times := _ranges(_timed_lines(lines, MAINTENANCE_TIME), ref):
                        entry.start = times[1]
            if entry.start is None and SOFT_VERSION_INFO.search(title):
                return []
        elif kind == "activity":
            pub_line = lines[0].strip() if lines and lines[0].startswith("发布日期：") else None
            if times := _ranges(_timed_lines(lines, ACTIVITY_TIME), ref, pub_line=pub_line):
                entry.start, entry.end = times
        else:
            matches = {match[0]: match for line in _timed_lines(lines, LIVE_TIME) if (match := LIVE_DATE.match(line))}
            if len(matches) == 1:
                match, = matches.values()
                entry.start = _point(match["date"], match[0], ref)
            elif not matches and (programs := _live_programs(title, lines, body, ref)):
                return ground_proposals(Proposals(events=programs), body, title)
        return ground_proposals(Proposals.model_validate({"events": [entry.model_dump()]}), body, title)
    except ValueError:
        return ground_proposals(Proposals(events=[
            Proposal(kind=kind, title=title[:200], title_quote=title[:200], start=None, end=None),
        ]), body, title)


def run_ffxiv_review(engine):
    return review_official_source(engine, FFXIV_SOURCE["source_key"], "ffxiv-official-v1",
                                  "自动审核 · 最终幻想14官网", ffxiv_candidates, match_version_number=True)
