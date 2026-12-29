"""The registration link of an approved campaign.

The link's token is derived from a server secret and only its hash is stored, so the database alone
gives nobody a working link, and opening the same campaign twice gives the same link.
"""

import base64
import hashlib
import hmac
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Campaign, CampaignInvitation


def _token(campaign_id: UUID) -> str:
    secret = get_settings().app_secret.get_secret_value().encode()
    digest = hmac.new(secret, b"join:" + campaign_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def waiting_for_activation(session: AsyncSession, run_id: UUID) -> list[UUID]:
    """Approved campaigns of a run whose registration page is not open yet."""
    return list(
        await session.scalars(
            select(Campaign.id)
            .outerjoin(CampaignInvitation, CampaignInvitation.campaign_id == Campaign.id)
            .where(
                Campaign.research_run_id == run_id,
                Campaign.campaign_status == "approved",
                CampaignInvitation.id.is_(None),
            )
            .order_by(Campaign.approved_at)
        )
    )


async def activate(session: AsyncSession, run_id: UUID) -> list[UUID]:
    """Open the registration page of every approved campaign. Doing it again changes nothing."""
    opened = []
    for campaign_id in await waiting_for_activation(session, run_id):
        added = await session.scalar(
            insert(CampaignInvitation)
            .values(campaign_id=campaign_id, token_hash=_hash(_token(campaign_id)))
            .on_conflict_do_nothing(index_elements=["campaign_id"])
            .returning(CampaignInvitation.campaign_id)
        )
        if added is not None:
            opened.append(added)
    return opened


async def link_of(session: AsyncSession, campaign_id: UUID) -> tuple[CampaignInvitation, str] | None:
    """The invitation and its address, once the campaign is active."""
    invitation = await session.scalar(select(CampaignInvitation).where(CampaignInvitation.campaign_id == campaign_id))
    token = _token(campaign_id)
    # They differ only if the secret was changed. The address would not work then.
    if invitation is None or not hmac.compare_digest(invitation.token_hash, _hash(token)):
        return None
    return invitation, f"{get_settings().public_base_url.rstrip('/')}/join/{token}"


async def campaign_for(session: AsyncSession, token: str) -> Campaign | None:
    """The campaign behind a link, as long as it is approved."""
    return await session.scalar(
        select(Campaign)
        .join(CampaignInvitation, CampaignInvitation.campaign_id == Campaign.id)
        .where(CampaignInvitation.token_hash == _hash(token), Campaign.campaign_status == "approved")
    )
