from fastapi import APIRouter
from fastapi import Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.feedback import router as feedback_router
from app.api.incidents import router as incidents_router
from app.api.investigation import router as investigation_router
from app.api.memory import router as memory_router
from app.api.responses import success
from app.core.database import get_db
from app.models.incident import Incident, IncidentTimelineEvent, Investigation
from app.schemas.incident import IncidentRead
from app.schemas.investigation import InvestigationRead, TimelineEventRead

api_router = APIRouter()
api_router.include_router(incidents_router, tags=["incidents"])
api_router.include_router(investigation_router)
api_router.include_router(feedback_router)
api_router.include_router(memory_router)


@api_router.get("/health", tags=["health"])
def health_check(db: Session = Depends(get_db)) -> dict[str, object]:
    db.execute(text("SELECT 1"))
    return success({"status": "ok", "database": "connected"})


@api_router.get("/history", tags=["incidents"])
def incident_history(
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    total = db.scalar(select(func.count()).select_from(Incident)) or 0
    incidents = db.scalars(
        select(Incident)
        .order_by(Incident.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    items = []
    for incident in incidents:
        investigations = db.scalars(
            select(Investigation)
            .where(Investigation.incident_id == incident.id)
            .order_by(Investigation.created_at.desc())
        ).all()
        timeline = db.scalars(
            select(IncidentTimelineEvent)
            .where(IncidentTimelineEvent.incident_id == incident.id)
            .order_by(IncidentTimelineEvent.created_at)
        ).all()
        items.append(
            {
                "incident": IncidentRead.model_validate(incident),
                "investigations": [
                    InvestigationRead.model_validate(item)
                    for item in investigations
                ],
                "timeline": [
                    TimelineEventRead.model_validate(item) for item in timeline
                ],
            }
        )
    return success({"items": items, "total": total, "limit": limit, "offset": offset})
