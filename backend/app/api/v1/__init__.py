from fastapi import APIRouter

from app.api.v1 import analytics, businesses, campaigns, dashboard, goals, network, runs, system

router = APIRouter(prefix="/api/v1")
for module in (dashboard, goals, runs, businesses, campaigns, analytics, network, system):
    router.include_router(module.router)
