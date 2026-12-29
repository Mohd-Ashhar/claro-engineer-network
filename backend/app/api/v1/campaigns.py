from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.db import Session
from app.schemas.campaigns import (
    Approve,
    CampaignDetail,
    CampaignListItem,
    CampaignStatus,
    CampaignUpdate,
    CampaignVersion,
    OfferCheck,
    OfferCheckRequest,
    TurnDown,
)
from app.schemas.common import Envelope, Page
from app.security import Authenticated, Operator, Reviewer
from app.services import approvals, campaigns
from app.services import campaign_views as views

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


@router.get("")
async def list_campaigns(
    _: Authenticated,
    session: Session,
    page: Annotated[Page, Depends()],
    run_id: UUID | None = None,
    status: CampaignStatus | None = None,
) -> Envelope[list[CampaignListItem]]:
    items, total = await views.list_campaigns(
        session, run_id=run_id, status=status, offset=page.offset, limit=page.limit
    )
    return Envelope(data=items, meta=page.meta(total))


@router.get("/{campaign_id}")
async def get_campaign(campaign_id: UUID, _: Authenticated, session: Session) -> Envelope[CampaignDetail]:
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.patch("/{campaign_id}")
async def update_campaign(
    campaign_id: UUID, body: CampaignUpdate, _: Operator, session: Session
) -> Envelope[CampaignDetail]:
    await campaigns.update(session, campaign_id, body)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/validate-offer")
async def validate_offer(
    campaign_id: UUID, body: OfferCheckRequest, _: Authenticated, session: Session
) -> Envelope[OfferCheck]:
    return Envelope(data=await campaigns.validate_offers(session, campaign_id, body))


@router.post("/{campaign_id}/submit")
async def submit_campaign(
    campaign_id: UUID, body: CampaignVersion, _: Operator, session: Session
) -> Envelope[CampaignDetail]:
    await campaigns.submit(session, campaign_id, body.version)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/approve")
async def approve_campaign(
    campaign_id: UUID, body: Approve, reviewer: Reviewer, session: Session
) -> Envelope[CampaignDetail]:
    await approvals.approve(session, campaign_id, reviewer.id, version=body.version, comments=body.comments)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/reject")
async def reject_campaign(
    campaign_id: UUID, body: TurnDown, reviewer: Reviewer, session: Session
) -> Envelope[CampaignDetail]:
    await approvals.reject(session, campaign_id, reviewer.id, version=body.version, comments=body.comments)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/pause")
async def close_registration(campaign_id: UUID, _: Operator, session: Session) -> Envelope[CampaignDetail]:
    await campaigns.set_registration_open(session, campaign_id, is_open=False)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/reopen")
async def reopen_registration(campaign_id: UUID, _: Operator, session: Session) -> Envelope[CampaignDetail]:
    await campaigns.set_registration_open(session, campaign_id, is_open=True)
    return Envelope(data=await views.campaign_detail(session, campaign_id))


@router.post("/{campaign_id}/request-revision")
async def request_revision(
    campaign_id: UUID, body: TurnDown, reviewer: Reviewer, session: Session
) -> Envelope[CampaignDetail]:
    await approvals.request_revision(session, campaign_id, reviewer.id, version=body.version, comments=body.comments)
    return Envelope(data=await views.campaign_detail(session, campaign_id))
