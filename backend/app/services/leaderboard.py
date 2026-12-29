"""The public leaderboard. Reads only the columns that a member agreed to show."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.models import CampaignOffer, LeaderboardPoint, Registration
from app.schemas.network import LeaderboardRow
from app.services.campaign_rules import campaign_rules
from app.services.geography import coverage_message, geography


async def leaderboard(
    session: AsyncSession, *, district: str | None, state: str | None, limit: int
) -> list[LeaderboardRow]:
    area, where = geography(), []
    if district:
        name = area.district_of(district)
        if name is None:
            raise AppError(422, "outside_area", coverage_message([district]))
        where.append(Registration.district == name)
    if state:
        where.append(func.lower(Registration.state) == state.lower())
    points = func.sum(LeaderboardPoint.points)
    rows = (
        await session.execute(
            select(
                # Equal points share a rank. The earlier registration is listed first.
                func.rank().over(order_by=points.desc()).label("rank"),
                Registration.display_name,
                Registration.district,
                Registration.state,
                points.label("points"),
                Registration.campaign_id,
            )
            .join(LeaderboardPoint, LeaderboardPoint.registration_id == Registration.id)
            .where(*where)
            .group_by(Registration.id)
            .order_by(points.desc(), Registration.registered_at)
            .limit(limit)
        )
    ).all()
    benefits = await _offers(session, {row.campaign_id for row in rows})
    return [
        LeaderboardRow(
            rank=row.rank,
            display_name=row.display_name,
            district=row.district,
            state=row.state,
            points=row.points,
            benefits=benefits.get(row.campaign_id, []),
        )
        for row in rows
    ]


async def _offers(session: AsyncSession, campaigns: set[UUID]) -> dict[UUID, list[str]]:
    rules = campaign_rules()
    found: dict[UUID, list[str]] = {}
    for campaign_id, kind in await session.execute(
        select(CampaignOffer.campaign_id, CampaignOffer.offer_type)
        .where(CampaignOffer.campaign_id.in_(campaigns))
        .order_by(CampaignOffer.offer_type)
    ):
        found.setdefault(campaign_id, []).append(rules.offer_name(kind))
    return found
