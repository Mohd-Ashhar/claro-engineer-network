from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.db import Session
from app.schemas.businesses import (
    AreaMatch,
    BusinessDetail,
    BusinessListItem,
    BusinessSort,
    DuplicateDecision,
    DuplicatePair,
    Evidence,
    VerificationStatus,
)
from app.schemas.common import Envelope, Page
from app.security import Authenticated
from app.services import business_views as views
from app.services.businesses import decide_duplicate

router = APIRouter(tags=["businesses"])
Score = Annotated[Decimal | None, Query(ge=0, le=100)]


@router.get("/businesses")
async def list_businesses(
    _: Authenticated,
    session: Session,
    page: Annotated[Page, Depends()],
    run_id: UUID | None = None,
    district: Annotated[str | None, Query(max_length=60)] = None,
    state: Annotated[str | None, Query(max_length=60)] = None,
    area_match: AreaMatch | None = None,
    verification_status: VerificationStatus | None = None,
    min_trust_score: Score = None,
    min_fit_score: Score = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    sort: BusinessSort = "trust_score",
) -> Envelope[list[BusinessListItem]]:
    items, total = await views.list_businesses(
        session,
        run_id=run_id,
        district=district,
        state=state,
        area_match=area_match,
        verification_status=verification_status,
        min_trust_score=min_trust_score,
        min_fit_score=min_fit_score,
        search=search,
        sort=sort,
        offset=page.offset,
        limit=page.limit,
    )
    return Envelope(data=items, meta=page.meta(total))


@router.get("/businesses/{business_id}")
async def get_business(business_id: UUID, _: Authenticated, session: Session) -> Envelope[BusinessDetail]:
    return Envelope(data=await views.business_detail(session, business_id))


@router.get("/businesses/{business_id}/evidence")
async def get_evidence(business_id: UUID, _: Authenticated, session: Session) -> Envelope[list[Evidence]]:
    return Envelope(data=await views.business_evidence(session, business_id))


@router.get("/runs/{run_id}/duplicates")
async def run_duplicates(run_id: UUID, _: Authenticated, session: Session) -> Envelope[list[DuplicatePair]]:
    return Envelope(data=await views.undecided_duplicates(session, run_id))


@router.post("/duplicates/{candidate_id}/resolve")
async def resolve_duplicate(
    candidate_id: UUID, body: DuplicateDecision, user: Authenticated, session: Session
) -> Envelope[None]:
    await decide_duplicate(session, candidate_id, user.id, body.same_business)
    return Envelope(data=None)
