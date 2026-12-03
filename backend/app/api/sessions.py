"""Session, CSRF, and session-history endpoints."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import generate_random_token
from app.db.session import get_db
from app.models.entities import SessionModel
from app.schemas.plans import TripPlanSummaryItem
from app.schemas.session import CsrfTokenResponse, SessionInfoResponse
from app.services.planning_service import list_session_plans
from app.services.session_service import (
    create_anonymous_session,
    delete_session_and_data,
    get_current_session,
)

router = APIRouter(prefix="/api/v1", tags=["sessions"])


@router.get("/csrf", response_model=CsrfTokenResponse, summary="Issue or fetch CSRF token")
def get_csrf_token(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> CsrfTokenResponse:
    """Issue a double-submit CSRF cookie for anonymous session bootstrapping."""
    existing = request.cookies.get(settings.csrf_cookie_name)
    token = existing if existing else generate_random_token()
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=token,
        httponly=False,
        samesite="lax",
        secure=settings.effective_cookie_secure,
        path="/",
    )
    return CsrfTokenResponse(csrf_token=token)


@router.post(
    "/sessions",
    response_model=SessionInfoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create anonymous session",
)
def create_session(
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> SessionInfoResponse:
    """Create a new anonymous session and set its HttpOnly cookie."""
    session_row, raw_token = create_anonymous_session(db, settings)
    max_age = settings.session_ttl_hours * 3600

    cookie_secure = settings.effective_cookie_secure
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=cookie_secure,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=session_row.csrf_token,
        httponly=False,
        samesite="lax",
        secure=cookie_secure,
        max_age=max_age,
        path="/",
    )
    return SessionInfoResponse(
        session_id=session_row.id,
        thread_id=session_row.id,
        csrf_token=session_row.csrf_token,
        expires_at=session_row.expires_at,
        created_at=session_row.created_at,
    )


@router.get(
    "/sessions/current",
    response_model=SessionInfoResponse,
    summary="Inspect current session",
)
def read_current_session(
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> SessionInfoResponse:
    """Return metadata for the currently authenticated anonymous session."""
    return SessionInfoResponse(
        session_id=current_session.id,
        thread_id=current_session.id,
        csrf_token=current_session.csrf_token,
        expires_at=current_session.expires_at,
        created_at=current_session.created_at,
    )


@router.get(
    "/sessions/current/plans",
    response_model=list[TripPlanSummaryItem],
    summary="List saved trip plans for current session",
)
def read_current_session_plans(
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
) -> list[TripPlanSummaryItem]:
    """Return all saved trip plans belonging to the active anonymous session."""
    return list_session_plans(db, current_session.id)


@router.delete(
    "/sessions/current",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Permanently delete current session and all associated trip data",
)
def delete_current_session(
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    current_session: SessionModel = Depends(get_current_session),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> None:
    """Delete the current session, plans, jobs, and events, and clear session cookies."""
    delete_session_and_data(db, current_session)
    cookie_secure = settings.effective_cookie_secure
    response.set_cookie(
        key=settings.session_cookie_name,
        value="",
        httponly=True,
        samesite="lax",
        secure=cookie_secure,
        max_age=0,
        expires=0,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value="",
        httponly=False,
        samesite="lax",
        secure=cookie_secure,
        max_age=0,
        expires=0,
        path="/",
    )
