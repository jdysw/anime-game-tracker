from sqlalchemy import or_, select

from apps.api.models import Announcement, Event, Source


def game_events(source):
    return select(Event).join(Announcement).join(Source).where(
        Source.game == source.game, Source.region == source.region, Event.active.is_(True),
    )


def possible_duplicates(db, source, kind, day, clock, *, limit=10):
    query = game_events(source).where(Event.kind == kind, Event.starts_on == day)
    if clock:
        query = query.where(or_(Event.starts_at.is_(None), Event.starts_at == clock))
    return list(db.scalars(query.order_by(Event.id).limit(limit)))


def same_schedule(event, proposal):
    if event.starts_on != proposal.start.day:
        return False
    fields = [(event.starts_at, proposal.start.clock)]
    if proposal.end:
        fields.extend([(event.ends_on, proposal.end.day), (event.ends_at, proposal.end.clock)])
    return all(before is None or after is None or before == after for before, after in fields)
