from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.db import Session
from app.schemas.common import Envelope, Page
from app.schemas.network import (
    AnalyticsOverview,
    CampaignAnalytics,
    EventCreate,
    Recommendations,
    RegistrationListItem,
)
from app.security import Authenticated, Operator
from app.services import analytics, learning, registration

router = APIRouter(tags=["analytics"])


@router.get("/analytics")
async def get_overview(_: Authenticated, session: Session) -> Envelope[AnalyticsOverview]:
    return Envelope(data=await analytics.overview(session))


@router.get("/campaigns/{campaign_id}/analytics")
async def get_campaign_analytics(campaign_id: UUID, _: Authenticated, session: Session) -> Envelope[CampaignAnalytics]:
    return Envelope(data=await analytics.of_campaign(session, campaign_id))


@router.post("/campaigns/{campaign_id}/events", status_code=201)
async def record_event(
    campaign_id: UUID, body: EventCreate, user: Operator, session: Session
) -> Envelope[CampaignAnalytics]:
    await analytics.record(session, campaign_id, user.id, body)
    return Envelope(data=await analytics.of_campaign(session, campaign_id))


@router.delete("/campaigns/{campaign_id}/events/{event_id}")
async def remove_event(campaign_id: UUID, event_id: UUID, _: Operator, session: Session) -> Envelope[CampaignAnalytics]:
    await analytics.remove(session, campaign_id, event_id)
    return Envelope(data=await analytics.of_campaign(session, campaign_id))


@router.get("/campaigns/{campaign_id}/recommendations")
async def get_recommendations(campaign_id: UUID, _: Authenticated, session: Session) -> Envelope[Recommendations]:
    return Envelope(data=await learning.read(session, campaign_id))


@router.post("/campaigns/{campaign_id}/recommendations", status_code=202)
async def request_recommendations(campaign_id: UUID, _: Operator, session: Session) -> Envelope[Recommendations]:
    await learning.request(session, campaign_id)
    return Envelope(data=await learning.read(session, campaign_id))


# Personal details, so not for every role.
@router.get("/campaigns/{campaign_id}/registrations")
async def list_registrations(
    campaign_id: UUID, _: Operator, session: Session, page: Annotated[Page, Depends()]
) -> Envelope[list[RegistrationListItem]]:
    items, total = await registration.list_registrations(session, campaign_id, offset=page.offset, limit=page.limit)
    return Envelope(data=items, meta=page.meta(total))


@router.delete("/campaigns/{campaign_id}/registrations/{registration_id}", status_code=204)
async def delete_registration(campaign_id: UUID, registration_id: UUID, _: Operator, session: Session) -> None:
    """For a person who asks for it. Their points and their row on the leaderboard go too."""
    await registration.delete_registration(session, campaign_id, registration_id)
