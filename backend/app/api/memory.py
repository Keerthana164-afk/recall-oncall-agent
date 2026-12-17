from typing import Any

from fastapi import APIRouter, Query

from app.api.responses import success
from app.services.hindsight_service import (
    HindsightServiceError,
    health_check,
    list_memories,
    reflect_incidents,
)

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("/status")
def memory_status() -> dict[str, Any]:
    try:
        status_data = health_check()
    except HindsightServiceError as error:
        return success(
            {
                "connected": False,
                "status": "unavailable",
                "error": str(error),
            }
        )
    return success(
        {
            "connected": True,
            "status": "available",
            "api_version": status_data["api_version"],
            "features": status_data["features"],
        }
    )


@router.get("/records")
def memory_records(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search_query: str | None = None,
) -> dict[str, Any]:
    return success(
        list_memories(limit=limit, offset=offset, search_query=search_query)
    )


@router.get("/insights")
def memory_insights(
    service_name: str | None = None,
    symptoms: str | None = None,
    error_signature: str | None = None,
    deployment_context: str | None = None,
) -> dict[str, Any]:
    return success(
        reflect_incidents(
            service_name=service_name,
            symptoms=symptoms,
            error_signature=error_signature,
            deployment_context=deployment_context,
        )
    )
