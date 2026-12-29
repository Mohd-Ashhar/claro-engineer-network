"""The only endpoints that work without signing in. All of them are limited per address."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.db import Session
from app.schemas.common import Envelope
from app.schemas.network import JoinPage, LeaderboardRow, Registered, RegistrationCreate
from app.services import leaderboard, registration
from app.services.rate_limit import at_most

router = APIRouter(tags=["network"])


@router.get("/join/{token}", dependencies=[Depends(at_most(60, "join"))])
async def get_join_page(token: str, session: Session) -> Envelope[JoinPage]:
    return Envelope(data=await registration.join_page(session, token))


@router.post("/join/{token}/register", status_code=201, dependencies=[Depends(at_most(10, "register"))])
async def register(token: str, body: RegistrationCreate, session: Session) -> Envelope[Registered]:
    return Envelope(data=await registration.register(session, token, body))


@router.get("/leaderboard", dependencies=[Depends(at_most(60, "leaderboard"))])
async def get_leaderboard(
    session: Session,
    district: Annotated[str | None, Query(max_length=60)] = None,
    state: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Envelope[list[LeaderboardRow]]:
    return Envelope(data=await leaderboard.leaderboard(session, district=district, state=state, limit=limit))
