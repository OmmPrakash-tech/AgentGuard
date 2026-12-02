from fastapi import FastAPI

from backend.app.core.config import settings
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.authorization import router as authorization_router

app = FastAPI(
    title=settings.app_name,
    description=(
        "Security and authorization gateway "
        "for AI agents."
    ),
    version="0.1.0",
    debug=settings.debug,
)


@app.get("/", tags=["Root"])
async def root():

    return {
        "project": settings.app_name,
        "status": "running",
        "environment": settings.app_env,
        "version": "0.1.0",
    }


app.include_router(health_router)

app.include_router(authorization_router)