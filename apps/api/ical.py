from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")


def escape(value):
    return str(value).replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace(
        "\n", "\\n",
    ).replace(";", "\\;").replace(",", "\\,")


def fold(line):
    parts = []
    part = ""
    size = 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append(part)
            part, size = " ", 1
        part += char
        size += width
    return "\r\n".join([*parts, part])


def event_date(day, clock):
    if not clock:
        return "VALUE=DATE:" + day.strftime("%Y%m%d")
    moment = datetime.fromisoformat(f"{day.isoformat()}T{clock}").replace(tzinfo=SHANGHAI)
    return ":" + moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def calendar_feed(rows, previews, now, latest_changes):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//国服二游日历//Schedule//ZH", "CALSCALE:GREGORIAN"]
    for row in rows:
        start, end = row["starts_on"], row["ends_on"]
        start_time, end_time = row["starts_at"], row["ends_at"]
        evidence = row["evidence"]
        sequence, observed_at = latest_changes.get(row["id"], (0, evidence["observed_at"]))
        stamp = datetime.fromisoformat(observed_at)
        stamp = stamp.replace(tzinfo=SHANGHAI) if stamp.tzinfo is None else stamp
        stamp = stamp.astimezone(timezone.utc)
        lines += [
            "BEGIN:VEVENT", f"UID:event-{row['id']}@games.zhixia.uk",
            f"SEQUENCE:{sequence}",
            "DTSTAMP:" + stamp.strftime("%Y%m%dT%H%M%SZ"),
            "LAST-MODIFIED:" + stamp.strftime("%Y%m%dT%H%M%SZ"),
            "DTSTART" + (";" if not start_time else "") + event_date(start, start_time),
            "SUMMARY:" + escape(row["game"] + " · " + row["title"]),
            "DESCRIPTION:" + escape("\n".join(filter(None, (row.get("end_hint"), evidence["url"])))),
        ]
        if end and start_time and end_time:
            lines.append("DTEND" + event_date(end, end_time))
        elif not start_time and (end or start) < date.max:
            lines.append("DTEND;" + event_date((end or start) + timedelta(days=1), None))
        lines.append("END:VEVENT")
    for row in previews:
        day = date.fromisoformat(row["day"])
        lines += [
            "BEGIN:VEVENT", "UID:preview-" + escape(row["id"]) + "@games.zhixia.uk",
            "DTSTAMP:" + now.strftime("%Y%m%dT%H%M%SZ"),
            "DTSTART;" + event_date(day, None), "STATUS:TENTATIVE",
            "SUMMARY:" + escape(("【官方预告】" if row["status"] == "official_preview" else "【预测】")
                                + row["game"] + " · " + row["title"]),
            "DESCRIPTION:" + escape(row["url"]), "END:VEVENT",
        ]
    return "\r\n".join(fold(line) for line in [*lines, "END:VCALENDAR", ""])
