from uuid import UUID

from fastapi import APIRouter

from app.db import Session
from app.schemas.common import Envelope
from app.schemas.evaluations import (
    Assess,
    ConclusionInput,
    EvaluationDetail,
    EvaluationReport,
    SampleListItem,
    SampleRequest,
)
from app.security import Authenticated, Operator
from app.services import evaluation

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


@router.get("")
async def list_samples(_: Authenticated, session: Session) -> Envelope[list[SampleListItem]]:
    return Envelope(data=await evaluation.list_samples(session))


@router.post("", status_code=201)
async def draw_sample(body: SampleRequest, _: Operator, session: Session) -> Envelope[EvaluationDetail]:
    await evaluation.draw(session, body.run_id)
    return Envelope(data=await evaluation.detail(session, body.run_id))


@router.get("/{run_id}")
async def get_evaluation(run_id: UUID, _: Authenticated, session: Session) -> Envelope[EvaluationDetail]:
    return Envelope(data=await evaluation.detail(session, run_id))


@router.put("/{run_id}/cases/{case_id}")
async def assess_case(
    run_id: UUID, case_id: UUID, body: Assess, user: Authenticated, session: Session
) -> Envelope[EvaluationDetail]:
    await evaluation.assess(session, run_id, case_id, user.id, body)
    return Envelope(data=await evaluation.detail(session, run_id))


@router.put("/{run_id}/conclusion")
async def write_conclusion(
    run_id: UUID, body: ConclusionInput, user: Authenticated, session: Session
) -> Envelope[EvaluationDetail]:
    await evaluation.conclude(session, run_id, user.id, body)
    return Envelope(data=await evaluation.detail(session, run_id))


@router.get("/{run_id}/report")
async def get_report(run_id: UUID, _: Authenticated, session: Session) -> Envelope[EvaluationReport]:
    return Envelope(data=await evaluation.report(session, run_id))
