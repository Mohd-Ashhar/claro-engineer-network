from fastapi import APIRouter

from app.api.v1 import dashboard, goals, runs, system

router = APIRouter(prefix="/api/v1")
for module in (dashboard, goals, runs, system):
    router.include_router(module.router)
