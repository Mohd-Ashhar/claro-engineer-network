from fastapi import APIRouter

from app.api.v1 import businesses, dashboard, goals, runs, system

router = APIRouter(prefix="/api/v1")
for module in (dashboard, goals, runs, businesses, system):
    router.include_router(module.router)
