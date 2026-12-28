from fastapi import APIRouter

from app.api.v1 import dashboard

router = APIRouter(prefix="/api/v1")
router.include_router(dashboard.router)
