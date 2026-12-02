import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from backend.app.core.config import settings


approver_key_header = APIKeyHeader(
    name="X-AgentGuard-Approver-Key",
    auto_error=False,
)


def get_authenticated_approver(
    api_key: str | None = Security(approver_key_header),
) -> str:
    if not settings.approver_api_key:
        raise HTTPException(
            status_code=503,
            detail="Approver authentication is not configured",
        )

    if not api_key or not secrets.compare_digest(
        api_key,
        settings.approver_api_key,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing approver credentials",
        )

    return settings.approver_identity


execution_key_header = APIKeyHeader(
    name="X-AgentGuard-Execution-Key",
    auto_error=False,
)


def get_authenticated_executor(
    api_key: str | None = Security(execution_key_header),
) -> str:
    if not settings.execution_api_key:
        raise HTTPException(
            status_code=503,
            detail="Execution authentication is not configured",
        )

    if not api_key or not secrets.compare_digest(
        api_key,
        settings.execution_api_key,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing execution credentials",
        )

    return "trusted-execution-service"