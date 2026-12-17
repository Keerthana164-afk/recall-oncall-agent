from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.responses import success
from app.core.database import get_db
from app.schemas.feedback import FixFailedRequest, FixWorkedRequest
from app.services.incident_agent import record_fix_failed, record_fix_worked

router = APIRouter(prefix="/incidents", tags=["engineer feedback"])


def _record_feedback(
    operation: Callable[[], Any], db: Session
) -> dict[str, object]:
    try:
        return success(operation())
    except LookupError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except ValueError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Feedback conflicts with existing incident history.",
        ) from error


@router.post("/{id}/resolve")
def resolve_incident(
    id: str,
    feedback: FixWorkedRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return _record_feedback(
        lambda: record_fix_worked(db, id, feedback),
        db,
    )


@router.post("/{id}/fail")
def report_failed_fix(
    id: str,
    feedback: FixFailedRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return _record_feedback(
        lambda: record_fix_failed(db, id, feedback),
        db,
    )
