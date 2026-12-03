from datetime import datetime, timezone

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased

from apps.api.models import CollectionRun
from workers.collection_runs import ERROR_LABELS, RUN_TIMEOUT, timestamp


def collection_status(db):
    run = CollectionRun
    next_attempt = aliased(run)
    cutoff = timestamp(datetime.now(timezone.utc) - RUN_TIMEOUT)
    retry_arrived = select(next_attempt.id).where(
        next_attempt.task_id == run.task_id, next_attempt.attempt > run.attempt,
    ).exists()
    interrupted = or_(
        and_(run.status == "running", run.started_at <= cutoff),
        and_(run.status == "retrying", run.finished_at <= cutoff, ~retry_arrived),
    )
    status = case((interrupted, "interrupted"), else_=run.status)
    code = case((interrupted, "interrupted"), else_=run.error_code)
    query = select(
        run.id, run.source_key, run.task_id, run.trigger, run.attempt,
        run.started_at, run.finished_at, status.label("status"), code.label("error_code"), run.counts,
    )
    latest = query.add_columns(func.row_number().over(
        partition_by=run.source_key, order_by=run.id.desc(),
    ).label("position")).where(status.in_(("succeeded", "failed", "interrupted"))).subquery()
    alerts = select(
        latest.c.id, latest.c.source_key, latest.c.task_id, latest.c.trigger, latest.c.attempt,
        latest.c.started_at, latest.c.finished_at, latest.c.status, latest.c.error_code, latest.c.counts,
    ).where(latest.c.position == 1, latest.c.status != "succeeded").order_by(latest.c.id.desc())
    discovery = db.execute(query.where(
        run.source_key == "launch-discovery-cn", run.status == "succeeded",
    ).order_by(run.id.desc()).limit(1)).mappings().first()
    return {
        "runs": [describe(row) for row in db.execute(query.order_by(run.id.desc()).limit(30)).mappings()],
        "alerts": [describe(row) for row in db.execute(alerts).mappings()],
        "launch_discovery": describe(discovery) if discovery else None,
    }


def describe(row):
    return {**row, "error_message": ERROR_LABELS.get(row["error_code"])}
