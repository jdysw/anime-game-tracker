from datetime import datetime, timezone


def format_utc_iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)
    return moment.isoformat(timespec="microseconds")


def utc_now_iso() -> str:
    return format_utc_iso(datetime.now(timezone.utc))
