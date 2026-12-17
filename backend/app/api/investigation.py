from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.incidents import find_incident
from app.api.responses import success
from app.core.database import get_db
from app.services.investigation_service import investigate_existing_incident

router = APIRouter(prefix="/incidents", tags=["investigations"])


@router.post("/{id}/investigate", status_code=status.HTTP_201_CREATED)
def investigate(
    id: str,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    incident = find_incident(db, id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return success(investigate_existing_incident(db, incident))
