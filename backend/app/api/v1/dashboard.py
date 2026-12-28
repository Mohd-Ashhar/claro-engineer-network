from fastapi import APIRouter

from app.db import Session
from app.schemas.common import Envelope
from app.schemas.dashboard import BudgetStatus, DashboardSummary, Me
from app.security import Authenticated
from app.services import dashboard

router = APIRouter(tags=["dashboard"])


@router.get("/me")
async def me(user: Authenticated) -> Envelope[Me]:
    return Envelope(data=Me.model_validate(user))


@router.get("/dashboard/summary")
async def summary(_: Authenticated, session: Session) -> Envelope[DashboardSummary]:
    return Envelope(data=await dashboard.dashboard_summary(session))


@router.get("/budget")
async def budget(_: Authenticated, session: Session) -> Envelope[BudgetStatus]:
    return Envelope(data=await dashboard.budget_status(session))
