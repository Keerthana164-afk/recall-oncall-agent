from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from uuid import UUID

from app.core.database import get_db
from app.schemas.incident import IncidentCreate
from app.services.investigation_service import (
    get_investigation_result,
    investigate_incident,
)
from app.services.provider_interface import (
    InvestigationProviderError,
    InvestigationResponse,
)

router = APIRouter(prefix="/incidents")


@router.post(
    "/investigate",
    response_model=InvestigationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_investigation(
    incident: IncidentCreate,
    db: Session = Depends(get_db),
) -> InvestigationResponse:
    try:
        return investigate_incident(db, incident)
    except InvestigationProviderError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Incident ID '{incident.incident_id}' already exists.",
        ) from error


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationResponse,
)
def read_investigation(
    investigation_id: UUID,
    db: Session = Depends(get_db),
) -> InvestigationResponse:
    result = get_investigation_result(db, investigation_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found.",
        )
    return result
