"""Normalize existing active Event titles in-place with full revision history.

Usage:
    uv run python scripts/normalize_existing_titles.py              # dry-run preview
    uv run python scripts/normalize_existing_titles.py --apply      # apply valid normalizations
    uv run python scripts/normalize_existing_titles.py --apply --deactivate-invalid
"""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.calendar_visibility import activity_type
from apps.api.db import make_engine
from apps.api.game_identity import actual_game_name
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from apps.api.title_normalization import normalize_event_title, validate_event_title
from workers.publishers.event_history import record
from workers.publishers.event_matching import _r1999_identity, bracketed_lead_name


def _event_rank(source_key: str, title: str) -> tuple[int, int, int]:
    is_primary = 0 if source_key.endswith("-cn-bili") else 1
    has_up = 1 if " · " in title else 0
    return (is_primary, has_up, len(title))


def main() -> None:
    parser = argparse.ArgumentParser(description="按统一命名规范检查/迁移存量活跃日程标题")
    parser.add_argument("--apply", action="store_true", help="将合规的规范化标题写回数据库（默认仅预览）")
    parser.add_argument(
        "--deactivate-invalid",
        action="store_true",
        help="配合 --apply 使用，将不满足强规范（如缺 UP 角色卡池）的历史事件置为 inactive",
    )
    parser.add_argument(
        "--dedup-cross-source",
        action="store_true",
        help="配合 --apply 使用，下线跨来源同时间同核心名的历史重复日程（保留官方主源/完整标题）",
    )
    args = parser.parse_args()

    engine = make_engine()
    updated = 0
    deactivated = 0
    deduped = 0
    invalid_count = 0

    try:
        with Session(engine) as db, db.begin():
            rows = db.execute(
                select(Event, Source, AnnouncementRevision)
                .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
                .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
                .join(Source)
                .where(Event.active.is_(True))
                .order_by(Event.id)
            ).all()

            valid_rows: list[tuple[Event, Source, AnnouncementRevision, str, str]] = []
            for event, source, revision in rows:
                game = actual_game_name(source, revision) or source.game
                excerpt = event.evidence_excerpt or ""
                normalized = normalize_event_title(game, event.kind, event.title, excerpt=excerpt)
                errors = validate_event_title(game, event.kind, normalized, excerpt=excerpt)
                if errors:
                    invalid_count += 1
                    print(f"[INVALID] #{event.id} {game} ({event.kind}): {event.title!r} -> {'; '.join(errors)}")
                    if args.apply and args.deactivate_invalid:
                        record(db, event, event.evidence_id, active=False)
                        deactivated += 1
                    continue
                valid_rows.append((event, source, revision, game, normalized))
                if normalized != event.title:
                    print(f"[RENAME ] #{event.id} {game} ({event.kind}): {event.title}  ==>  {normalized}")
                    if args.apply:
                        event.title = normalized
                        record(db, event, event.evidence_id, active=True)
                    updated += 1

            # Cross-source duplicate detection among remaining active valid events
            groups: dict[tuple, list[tuple[Event, Source, str]]] = {}
            for event, source, revision, game, norm_title in valid_rows:
                schedule_key = (event.starts_on, event.starts_at, event.ends_on, event.ends_at)
                if game == "重返未来：1999" and event.kind == "activity":
                    ident = _r1999_identity(norm_title, revision, event.evidence_excerpt or "")
                    group_key = (game, event.kind, schedule_key, "r1999", ident)
                else:
                    lead = bracketed_lead_name(norm_title)
                    if not lead:
                        continue
                    act = activity_type(game, norm_title, event.evidence_excerpt or "") if event.kind == "activity" else event.kind
                    group_key = (game, event.kind, schedule_key, act, lead)
                groups.setdefault(group_key, []).append((event, source, norm_title))

            for group_key, members in groups.items():
                if len(members) <= 1 or len({src.key for _, src, _ in members}) <= 1:
                    continue
                members_sorted = sorted(
                    members,
                    key=lambda row: (_event_rank(row[1].key, row[2]), -row[0].id),
                    reverse=True,
                )
                keeper = members_sorted[0]
                for dup_event, dup_source, dup_title in members_sorted[1:]:
                    print(
                        f"[DEDUP  ] #{dup_event.id} ({dup_source.key}) {dup_title!r} "
                        f"-> duplicate of #{keeper[0].id} ({keeper[1].key}) {keeper[2]!r}"
                    )
                    if args.apply and args.dedup_cross_source:
                        record(db, dup_event, dup_event.evidence_id, active=False)
                        deduped += 1

        mode = "APPLIED" if args.apply else "DRY-RUN"
        print(f"\n[{mode}] updated={updated}, invalid={invalid_count}, deactivated={deactivated}, deduped={deduped}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
