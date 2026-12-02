import os
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from workers.collection_status import collection_status
from workers.publishers.review import Kind, ReviewedSchedule, ReviewRequest, review_candidate
from workers.publishers.review_view import batch_details, list_review_batches

bearer = HTTPBearer(auto_error=False)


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


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["approved", "rejected"]
    reason: str = ""
    event_id: int | None = None
    link_event_id: int | None = None
    distinct: bool = False
    title: str | None = None
    kind: Kind | None = None
    schedule: ReviewedSchedule | None = None


def review_router(get_engine):
    router = APIRouter(prefix="/admin", dependencies=[Depends(identify_operator)])

    @router.get("/collection")
    def collection():
        with Session(get_engine()) as db:
            return collection_status(db)

    @router.get("/batches")
    def batches(pending: bool = True, before: Annotated[int | None, Query(gt=0)] = None):
        with Session(get_engine()) as db:
            return list_review_batches(db, pending=pending, before=before)

    @router.get("/batches/{batch_id}")
    def batch(batch_id: int):
        try:
            with Session(get_engine()) as db:
                return batch_details(db, batch_id, include_body=True)
        except ValueError as error:
            raise HTTPException(404, str(error), headers={"Cache-Control": "no-store"}) from None

    @router.post("/batches/{batch_id}/candidates/{candidate_number}/decision")
    def decide(batch_id: int, candidate_number: int, decision: Decision,
               operator: Annotated[str, Depends(identify_operator)]):
        try:
            review = ReviewRequest(reviewer=operator, **decision.model_dump())
        except ValidationError as error:
            raise HTTPException(
                422, error.errors()[0]["msg"], headers={"Cache-Control": "no-store"},
            ) from None
        try:
            review_id, event_id = review_candidate(get_engine(), batch_id, candidate_number, review)
        except ValueError as error:
            raise HTTPException(409, str(error), headers={"Cache-Control": "no-store"}) from None
        return {"review_id": review_id, "event_id": event_id}

    return router
