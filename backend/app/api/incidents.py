from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.responses import success
from app.core.database import get_db
from app.models.incident import Incident, IncidentStatus, IncidentTimelineEvent, Investigation
from app.schemas.incident import IncidentCreate, IncidentRead
from app.schemas.investigation import InvestigationRead, TimelineEventRead
from app.services.hindsight_service import HindsightServiceError, retain_incident

router = APIRouter(prefix="/incidents", tags=["incidents"])


def find_incident(db: Session, identifier: str) -> Incident | None:
    try:
        incident_uuid = UUID(identifier)
    except ValueError:
        incident_uuid = None
    if incident_uuid is not None:
        incident = db.get(Incident, incident_uuid)
        if incident is not None:
            return incident
    return db.scalar(
        select(Incident).where(Incident.incident_id == identifier)
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_incident(
    payload: IncidentCreate,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    incident = Incident(**payload.model_dump())
    db.add(incident)
    try:
        db.commit()
        db.refresh(incident)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Incident ID '{payload.incident_id}' already exists.",
        ) from error

    try:
        retention = retain_incident(incident)
        memory = {
            "status": "retained" if retention.get("success") else "failed",
            "error": None if retention.get("success") else "Hindsight did not confirm retention.",
            "result": retention,
        }
    except HindsightServiceError as error:
        memory = {"status": "failed", "error": str(error), "result": None}
    return success(
        {"incident": IncidentRead.model_validate(incident), "memory": memory}
    )


@router.get("")
def list_incidents(
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    incident_status: IncidentStatus | None = Query(default=None, alias="status"),
    service_name: str | None = None,
) -> dict[str, object]:
    filters = []
    if incident_status is not None:
        filters.append(Incident.status == incident_status)
    if service_name:
        filters.append(Incident.service_name == service_name)
    total = db.scalar(
        select(func.count()).select_from(Incident).where(*filters)
    ) or 0
    incidents = db.scalars(
        select(Incident)
        .where(*filters)
        .order_by(Incident.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return success(
        {
            "items": [IncidentRead.model_validate(item) for item in incidents],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )


@router.get("/{id}/timeline")
def read_incident_timeline(
    id: str,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    incident = find_incident(db, id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    events = db.scalars(
        select(IncidentTimelineEvent)
        .where(IncidentTimelineEvent.incident_id == incident.id)
        .order_by(IncidentTimelineEvent.created_at)
    ).all()
    return success([TimelineEventRead.model_validate(event) for event in events])


@router.get("/{id}")
def read_incident(
    id: str,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    incident = find_incident(db, id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    investigations = db.scalars(
        select(Investigation)
        .where(Investigation.incident_id == incident.id)
        .order_by(Investigation.created_at.desc())
    ).all()
    return success(
        {
            "incident": IncidentRead.model_validate(incident),
            "investigations": [
                InvestigationRead.model_validate(item)
                for item in investigations
            ],
        }
    )
