from datetime import datetime, timedelta, timezone
import logging
import subprocess

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from apps.api.models import CollectionRun
from apps.api.time_utils import format_utc_iso
from workers.collectors.official_pages import ArchiveUnavailable, PageUnavailable
from workers.publishers.ingest import ingest

RUN_TIMEOUT = timedelta(minutes=30)
ERROR_LABELS = {
    "interrupted": "采集超时或运行中断",
    "source_unavailable": "官网暂不可用或页面格式发生变化",
    "network": "网络请求失败",
    "http_status": "来源返回异常状态",
    "bilibili_cooldown": "B 站返回 HTTP 412，冷却期间跳过本轮",
    "file_missing": "采集文件不存在",
    "input_invalid": "采集配置或数据格式无效",
    "retry_dispatch": "重试任务未能入队",
    "page_unavailable": "来源页面未返回有效内容，等待低频复查",
    "partial": "部分来源异常，已保留可用数据",
    "stale": "来源降级，使用历史缓存",
    "bridge_timeout": "卡池引擎运行超时",
    "bridge_failed": "卡池引擎执行失败",
    "internal": "采集发生内部错误，请检查任务日志",
}


def error_message(code):
    if code and code.startswith("http_") and code[5:].isdigit():
        return f"来源返回 HTTP {code[5:]}"
    if code and code.startswith("network_"):
        return "网络请求失败（" + code.removeprefix("network_") + "）"
    return ERROR_LABELS.get(code)


def timestamp(moment):
    return format_utc_iso(moment)


class CollectionFailed(Exception):
    def __init__(self, code, retryable=False):
        super().__init__(code, retryable)
        self.code = code
        self.retryable = retryable

    def __str__(self):
        return error_message(self.code) or self.code


def classify(error):
    if isinstance(error, subprocess.TimeoutExpired):
        return CollectionFailed("bridge_timeout", True)
    if isinstance(error, subprocess.CalledProcessError):
        return CollectionFailed("bridge_failed", True)
    if isinstance(error, PageUnavailable):
        return CollectionFailed("page_unavailable")
    if isinstance(error, ArchiveUnavailable):
        return CollectionFailed("source_unavailable", True)
    if isinstance(error, httpx.TransportError):
        name = type(error).__name__
        return CollectionFailed(f"network_{name}" if len(name) <= 24 else "network", True)
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return CollectionFailed(f"http_{code}", code in (408, 429) or code >= 500)
    if isinstance(error, FileNotFoundError):
        return CollectionFailed("file_missing")
    if isinstance(error, ValueError):
        return CollectionFailed("input_invalid")
    return CollectionFailed("internal")


def start_run(engine, source_key, task_id, attempt, trigger):
    if not 1 <= len(source_key) <= 100:
        raise ValueError("来源标识无效")
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        else:
            db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("tracker:collect:" + source_key, 0))))
        now = datetime.now(timezone.utc)
        db.execute(update(CollectionRun).where(
            CollectionRun.source_key == source_key, CollectionRun.status == "running",
            CollectionRun.started_at <= timestamp(now - RUN_TIMEOUT),
        ).values(status="interrupted", error_code="interrupted", finished_at=timestamp(now)))
        if db.scalar(select(CollectionRun.id).filter_by(task_id=task_id, attempt=attempt)) is not None:
            return None
        active = db.scalar(select(CollectionRun.id).filter_by(source_key=source_key, status="running"))
        run = CollectionRun(
            task_id=task_id, attempt=attempt, source_key=source_key, trigger=trigger,
            status="skipped" if active else "running", started_at=timestamp(now),
            finished_at=timestamp(now) if active else None,
        )
        db.add(run)
        db.flush()
        return run.id if not active else None


def finish_run(engine, run_id, status, *, prior="running", counts=None, error_code=None):
    with engine.begin() as connection:
        connection.execute(update(CollectionRun).where(
            CollectionRun.id == run_id, CollectionRun.status == prior,
        ).values(status=status, finished_at=timestamp(datetime.now(timezone.utc)),
                 counts=counts, error_code=error_code))


def collect(engine, run_id, location, source, *, can_retry):
    try:
        counts = ingest(engine, location, **source)
    except Exception as error:
        failure = classify(error)
        if failure.code == "internal":
            logging.getLogger(__name__).exception(
                "Unhandled error in collection run %s (source=%s)", run_id, source.get("source_key"),
            )
        status = "retrying" if can_retry and failure.retryable else "failed"
        finish_run(engine, run_id, status, error_code=failure.code)
        raise failure from None
    states = set(counts.get("components", {}).values())
    status = "succeeded"
    if states - {"ok", "stale"} or counts.get("skipped_articles"):
        status = "partial"
    elif "stale" in states:
        status = "stale"
    finish_run(engine, run_id, status, counts=counts,
               error_code=None if status == "succeeded" else status)
    return counts
