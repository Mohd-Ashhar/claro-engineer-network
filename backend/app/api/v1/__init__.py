from fastapi import APIRouter

from app.api.v1 import analytics, businesses, campaigns, dashboard, evaluations, goals, network, runs, system

router = APIRouter(prefix="/api/v1")
for module in (dashboard, goals, runs, businesses, campaigns, analytics, evaluations, network, system):
    router.include_router(module.router)
