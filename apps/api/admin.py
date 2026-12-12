import os
import re
import unicodedata
from datetime import date, datetime, timezone
from secrets import compare_digest
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.banner_previews import (
    OFFICIAL_SOURCES,
    derive_manual_preview_aliases,
    normalize_preview_version,
)
from apps.api.community_forecasts import (
    FEEDS,
    SNAPSHOT_ID,
    make_candidate_key,
    read_forecast_snapshot_full,
)
from apps.api.game_registry import infer_pool_type
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    ForecastArchive,
    ForecastDecision,
    ManualPreview,
    Source,
)
from apps.api.title_normalization import normalize_event_title, validate_event_title
from apps.api.version_context import banner_phase_from_text
from workers.collection_status import collection_status
from workers.processors.proposals import LocalDateTime, Proposal
from workers.publishers.candidate_policy import CandidateChanged
from workers.publishers.launch_leads import publish_launch_lead
from workers.publishers.review import ReviewedSchedule, ReviewRequest, review_candidate
from workers.publishers.review_view import batch_details, list_review_batches
from workers.reservation_status import withdraw_reservation

bearer = HTTPBearer(auto_error=False)


class ForecastDecisionRequest(BaseModel):
    candidate_key: str = Field(min_length=3, max_length=160)
    source_key: str = Field(min_length=1, max_length=100)
    game: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=32)
    phase: str = Field(default="", max_length=32)
    kind: Literal["banner", "version"] = "banner"
    raw_slug: str = Field(min_length=1, max_length=120)
    status: Literal["approved", "ignored", "reset"]
    title: str | None = Field(default=None, max_length=200)
    aliases: list[str] | None = None


class ManualPreviewRequest(BaseModel):
    game: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=32)
    kind: Literal["version", "banner"] = "version"
    phase: str = Field(default="", max_length=32)
    pool: Literal["", "role", "weapon"] = ""
    title: str = Field(min_length=1, max_length=200)
    aliases: list[str] | None = None
    day: str = Field(min_length=10, max_length=10)
    official: bool = True
    estimate: str | None = Field(default=None, max_length=200)
    source: str = Field(default="官方前瞻预告", min_length=1, max_length=200)
    url: str = Field(min_length=8, max_length=1000)


class CandidateDecision(BaseModel):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["approved", "rejected"]
    reason: str = Field(min_length=1, max_length=500)
    link_event_id: int | None = Field(default=None, gt=0)
    schedule: ReviewedSchedule | None = None


class ReservationDecision(BaseModel):
    observed_at: str = Field(min_length=1, max_length=32)


class LaunchLeadDecision(BaseModel):
    game: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    official_url: str = Field(min_length=8, max_length=1000)
    evidence: str = Field(min_length=1, max_length=8000)
    start: LocalDateTime


def identify_operator(
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    headers = {"Cache-Control": "no-store"}
    expected = os.getenv("TRACKER_ADMIN_TOKEN", "")
    operator = os.getenv("TRACKER_ADMIN_USER", "").strip()
    if len(expected) < 24 or not 1 <= len(operator) <= 100:
        raise HTTPException(503, "审核后台尚未配置", headers=headers)
    if credentials is None or not compare_digest(credentials.credentials.encode(), expected.encode()):
        raise HTTPException(401, "访问密钥无效", headers={**headers, "WWW-Authenticate": "Bearer"})
    response.headers.update(headers)
    return operator


def _official_forecast_replacement(candidate, previews):
    def normalized(value):
        return unicodedata.normalize("NFKC", value).casefold().strip()

    matches = {}
    for row in previews:
        if (row["status"] not in {"confirmed", "official_preview"}
                or any(row[key] != candidate[key] for key in ("game", "version", "kind"))):
            continue
        if row["status"] == "official_preview" and not row.get("announced_on"):
            continue
        if candidate["kind"] == "banner":
            phase = banner_phase_from_text(candidate["phase"])
            if not phase or phase != banner_phase_from_text(row.get("phase")):
                continue
            pool = infer_pool_type(candidate["game"], candidate["title"], candidate.get("pool", ""))
            if pool != (row.get("pool_type") or infer_pool_type(row["game"], row["title"], row.get("pool", ""))):
                continue
            names = {normalized(n) for n in [candidate["title"], *candidate["aliases"]] if len(n.strip()) >= 2}
            tokens = set(re.split(r"[\s·/「」【】（）()]+", normalized(row["title"])))
            if normalized(row["title"]) not in names and not (tokens & names):
                continue
        matches.setdefault((row["status"], row.get("event_id") or row["url"]), row)
    confirmed = [row for row in matches.values() if row["status"] == "confirmed"]
    options = confirmed or list(matches.values())
    if len(options) != 1:
        return None
    row = options[0]
    return {key: row.get(key) for key in ("title", "url", "status", "event_id", "announced_on")}


def _list_forecast_candidates(db: Session, previews=()) -> dict:
    latest_revisions = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
    snapshots = db.execute(
        select(AnnouncementRevision.body, Source, Announcement.observed_at).select_from(AnnouncementRevision)
        .join(Announcement).join(Source).where(
            Source.key.in_(FEEDS), Source.region == "CN", Announcement.external_id == SNAPSHOT_ID,
            AnnouncementRevision.id.in_(latest_revisions),
        )
    ).all()
    decisions = {item.candidate_key: item for item in db.scalars(select(ForecastDecision))}
    items = []
    for body, source, observed_at in snapshots:
        feed = FEEDS.get(source.key)
        if not feed:
            continue
        try:
            rows, pending_rows = read_forecast_snapshot_full(body)
        except (TypeError, ValueError, KeyError):
            continue
        for bucket, entries in (("pending", pending_rows), ("auto", rows)):
            for row in entries:
                raw_slug = row.get("raw_slug") or row["id"]
                cand_key = row.get("candidate_key") or make_candidate_key(
                    source.key, row["version"], row.get("phase", ""), raw_slug,
                )
                decision = decisions.get(cand_key)
                effective_status = (
                    decision.status if decision
                    else ("pending" if bucket == "pending" else "published")
                )
                items.append({
                    "candidate_key": cand_key,
                    "source_key": source.key,
                    "source_name": feed.name,
                    "source_url": feed.url,
                    "tier": feed.tier,
                    "game": feed.game,
                    "version": row["version"],
                    "phase": row.get("phase", ""),
                    "kind": row["kind"],
                    "pool": row.get("pool", ""),
                    "raw_slug": raw_slug,
                    "title": decision.title if decision and decision.title else row["title"],
                    "raw_title": row["title"],
                    "aliases": (decision.aliases if decision and decision.aliases else row.get("aliases", [])),
                    "estimated_on": row.get("estimated_on"),
                    "evidence": row["evidence"],
                    "observed_at": observed_at,
                    "status": effective_status,
                    "needs_name": bucket == "pending" and decision is None,
                    "reviewer": decision.reviewer if decision else None,
                    "reviewed_at": decision.reviewed_at if decision else None,
                })
    archived = {entry.candidate_key: entry.payload for entry in db.scalars(select(ForecastArchive))}
    latest_keys = {item["candidate_key"] for item in items}
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    seen = set()
    for item in [*items, *archived.values()]:
        key = item["candidate_key"]
        if key in seen:
            continue
        seen.add(key)
        previous = archived.get(key)
        official = _official_forecast_replacement(item, previews)
        if previous or official and item["status"] != "ignored":
            if not previous or (official and previous["official"]["status"] != "confirmed"):
                original_status = previous.get("original_status") if previous else item["status"]
                item.update(status="superseded", original_status=original_status, needs_name=False, official=official)
                statement = insert(ForecastArchive).values(candidate_key=key, payload=item)
                db.execute(statement.on_conflict_do_update(
                    index_elements=["candidate_key"], set_={"payload": statement.excluded.payload},
                    where=ForecastArchive.payload["official"]["status"].as_string() != "confirmed",
                ))
            else:
                item.update(previous)
            if key not in latest_keys:
                items.append(item)
    items.sort(key=lambda item: (
        0 if item["status"] == "pending" else 1 if item["status"] in ("published", "approved") else 2,
        item["game"], item["version"], item["phase"], item["candidate_key"],
    ))
    manual_rows = [
        {
            "id": item.id, "game": item.game, "version": item.version, "kind": item.kind,
            "phase": item.phase, "pool": item.pool, "title": item.title, "aliases": item.aliases,
            "day": item.day, "official": item.official, "estimate": item.estimate,
            "source": item.source, "url": item.url, "created_by": item.created_by, "created_at": item.created_at,
        }
        for item in db.scalars(select(ManualPreview).order_by(ManualPreview.id.desc()))
    ]
    return {
        "pending_count": sum(1 for item in items if item["status"] == "pending"),
        "items": items,
        "manual_previews": manual_rows,
        "supported_games": sorted(OFFICIAL_SOURCES),
    }


class PublicationCard(Proposal):
    revision_id: int = Field(gt=0)
    start: LocalDateTime
    reason: str = Field(min_length=1, max_length=500)
    distinct: bool = False
    link_event_id: int | None = Field(default=None, gt=0)


def review_router(get_engine, get_previews):
    router = APIRouter(prefix="/admin", dependencies=[Depends(identify_operator)])

    @router.get("/publication-source")
    def publication_source(url: Annotated[str, Query(min_length=8, max_length=2048)]):
        with Session(get_engine()) as db:
            row = db.execute(select(AnnouncementRevision, Source).join(
                Announcement, Announcement.id == AnnouncementRevision.announcement_id
            ).join(Source, Source.key == Announcement.source_key).where(
                AnnouncementRevision.url == url.strip()
            ).order_by(AnnouncementRevision.id.desc()).limit(1)).first()
            if not row:
                raise HTTPException(404, "未找到已采集的公告，请使用公告原文链接")
            revision, source = row
            return dict(id=revision.id, game=source.game, source=source.name, title=revision.title,
                        text=revision.body + "\n" + (revision.ocr_text or ""))

    @router.post("/publications")
    def publish_card(payload: PublicationCard, operator: Annotated[str, Depends(identify_operator)]):
        card = payload.model_dump(mode="json", include=set(Proposal.model_fields))
        try:
            decision, event = review_candidate(
                get_engine(), None, 1, ReviewRequest(status="approved", reviewer=operator,
                    reason=payload.reason, distinct=payload.distinct, link_event_id=payload.link_event_id),
                manual=(payload.revision_id, card),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"event_id": event, "review_id": decision}

    @router.get("/collection")
    def collection(before: Annotated[int | None, Query(gt=0)] = None):
        with Session(get_engine()) as db:
            return collection_status(db, before=before)

    @router.post("/reservations/{event_id}/withdraw")
    def confirm_withdrawal(event_id: int, payload: ReservationDecision,
                           operator: Annotated[str, Depends(identify_operator)]):
        with Session(get_engine()) as db, db.begin():
            try:
                withdraw_reservation(db, event_id, payload.observed_at, operator)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        return {"event_id": event_id}

    @router.get("/coverage")
    def coverage():
        from workers.collection_status import coverage_matrix

        with Session(get_engine()) as db:
            return coverage_matrix(db, get_previews())

    @router.get("/version-audit")
    def audit_versions():
        from workers.version_coverage_audit import version_audit

        with Session(get_engine()) as db:
            return version_audit(db, get_previews())

    @router.post("/launch-leads/{game_id}/publish")
    def publish_lead(game_id: Annotated[str, Field(pattern=r"^[0-9]{1,20}$")], payload: LaunchLeadDecision,
                     operator: Annotated[str, Depends(identify_operator)]):
        try:
            url = urlsplit(payload.official_url)
            if url.scheme != "https" or not url.hostname or url.username or url.password:
                raise ValueError("请填写官方公告的 HTTPS 链接")
            event_id = publish_launch_lead(get_engine(), game_id, payload.game.strip(), payload.official_url,
                                           payload.evidence, payload.start, operator)
        except ValueError as error:
            raise HTTPException(422, str(error), headers={"Cache-Control": "no-store"}) from None
        return {"event_id": event_id}

    @router.get("/batches")
    def batches(pending: bool = False, before: Annotated[int | None, Query(gt=0)] = None, withheld: bool = False):
        with Session(get_engine()) as db:
            return list_review_batches(db, pending=pending, before=before, withheld=withheld)

    @router.get("/batches/{batch_id}")
    def batch(batch_id: int):
        try:
            with Session(get_engine()) as db:
                return batch_details(db, batch_id, include_body=True)
        except ValueError as error:
            raise HTTPException(404, str(error), headers={"Cache-Control": "no-store"}) from None

    @router.post("/batches/{batch_id}/candidates/{number}/decision")
    def candidate_decision(batch_id: int, number: int, payload: CandidateDecision,
                           operator: Annotated[str, Depends(identify_operator)]):
        try:
            review_candidate(get_engine(), batch_id, number,
                             ReviewRequest(reviewer=operator, **payload.model_dump(exclude={"fingerprint"})),
                             expected=payload.fingerprint)
        except CandidateChanged as error:
            raise HTTPException(409, str(error), headers={"Cache-Control": "no-store"}) from None
        except ValueError as error:
            raise HTTPException(422, str(error), headers={"Cache-Control": "no-store"}) from None
        with Session(get_engine()) as db:
            return batch_details(db, batch_id, include_body=True)

    @router.get("/forecasts")
    def forecasts():
        previews = get_previews()
        with Session(get_engine()) as db, db.begin():
            return _list_forecast_candidates(db, previews)

    @router.post("/forecasts/decision")
    def decide_forecast(payload: ForecastDecisionRequest, operator: Annotated[str, Depends(identify_operator)]):
        with Session(get_engine()) as db, db.begin():
            if db.get(ForecastArchive, payload.candidate_key):
                raise HTTPException(409, "候选已被官方日程取代")
            existing = db.scalar(select(ForecastDecision).where(
                ForecastDecision.candidate_key == payload.candidate_key,
            ))
            if payload.status == "reset":
                if existing is not None:
                    db.delete(existing)
                return {"status": "reset", "candidate_key": payload.candidate_key}
            clean_title = (payload.title or "").strip() or None
            if payload.status == "approved" and not clean_title:
                raise HTTPException(422, "通过预测候选时请填写中文名称", headers={"Cache-Control": "no-store"})
            clean_aliases = [alias.strip() for alias in (payload.aliases or []) if alias.strip()]
            if clean_title and clean_title not in clean_aliases:
                clean_aliases.insert(0, clean_title)
            now_iso = datetime.now(timezone.utc).isoformat()
            if existing is None:
                db.add(ForecastDecision(
                    candidate_key=payload.candidate_key,
                    source_key=payload.source_key,
                    game=payload.game,
                    version=payload.version,
                    phase=payload.phase,
                    kind=payload.kind,
                    raw_slug=payload.raw_slug,
                    status=payload.status,
                    title=clean_title,
                    aliases=clean_aliases or None,
                    reviewer=operator,
                    reviewed_at=now_iso,
                ))
            else:
                existing.status = payload.status
                existing.title = clean_title
                existing.aliases = clean_aliases or None
                existing.reviewer = operator
                existing.reviewed_at = now_iso
        return {"status": payload.status, "candidate_key": payload.candidate_key}

    @router.post("/previews")
    def create_manual_preview(payload: ManualPreviewRequest, operator: Annotated[str, Depends(identify_operator)]):
        headers = {"Cache-Control": "no-store"}
        if payload.game not in OFFICIAL_SOURCES:
            raise HTTPException(422, f"暂不支持的游戏：{payload.game}", headers=headers)
        clean_version = normalize_preview_version(payload.version)
        if not clean_version:
            raise HTTPException(422, "版本号不能为空", headers=headers)
        clean_source = payload.source.strip()
        if not clean_source:
            raise HTTPException(422, "来源名称不能为空", headers=headers)
        if payload.kind == "banner" and payload.pool not in {"role", "weapon"}:
            raise HTTPException(422, "卡池预告必须明确选择角色池或武器池", headers=headers)
        if payload.kind == "version" and payload.pool != "":
            raise HTTPException(422, "版本更新预告不支持设置卡池类型", headers=headers)
        try:
            date.fromisoformat(payload.day)
        except ValueError:
            raise HTTPException(422, "日期格式应为 YYYY-MM-DD", headers=headers) from None
        parsed_url = urlsplit(payload.url.strip())
        if parsed_url.scheme != "https" or not parsed_url.hostname:
            raise HTTPException(422, "来源链接必须为有效的 https 地址", headers=headers)
        clean_title = normalize_event_title(payload.game, payload.kind, payload.title)
        title_errors = validate_event_title(payload.game, payload.kind, clean_title, strict_banner_up=False)
        if title_errors:
            raise HTTPException(422, "；".join(title_errors), headers=headers)
        clean_aliases = derive_manual_preview_aliases(payload.kind, clean_title, payload.aliases)
        row = ManualPreview(
            game=payload.game,
            version=clean_version,
            kind=payload.kind,
            phase=payload.phase.strip() if payload.kind == "banner" else "",
            pool=payload.pool if payload.kind == "banner" else "",
            title=clean_title,
            aliases=clean_aliases,
            day=payload.day,
            official=payload.official,
            estimate=(payload.estimate or "").strip() or None,
            source=clean_source,
            url=payload.url.strip(),
            created_by=operator,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with Session(get_engine()) as db, db.begin():
            db.add(row)
            db.flush()
            preview_id = row.id
            preview_kind = row.kind
            preview_pool = row.pool
        return {"id": preview_id, "status": "created", "kind": preview_kind, "pool": preview_pool}

    @router.delete("/previews/{preview_id}")
    def delete_manual_preview(preview_id: int):
        with Session(get_engine()) as db, db.begin():
            row = db.get(ManualPreview, preview_id)
            if row is None:
                raise HTTPException(404, "手动预告不存在", headers={"Cache-Control": "no-store"})
            db.delete(row)
        return {"id": preview_id, "status": "deleted"}

    return router
