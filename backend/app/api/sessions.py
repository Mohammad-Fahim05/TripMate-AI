"""Session, CSRF, and session-history endpoints."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import generate_random_token
from app.db.session import get_db
from app.models.entities import SessionModel, UserModel
from app.schemas.plans import TripPlanSummaryItem
from app.schemas.session import CsrfTokenResponse, SessionInfoResponse, SessionSummaryItem
from app.services.auth_service import get_optional_current_user
from app.services.planning_service import list_session_plans
from app.services.session_service import (
    ActorScope,
    clear_session_cookie,
    create_anonymous_session,
    delete_session_and_data,
    get_actor_scope,
    get_current_session,
    set_session_cookies,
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
    summary="Create browser session (anonymous or linked to logged-in user)",
)
def create_session(
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    current_user: UserModel | None = Depends(get_optional_current_user),  # noqa: B008
) -> SessionInfoResponse:
    """Create a new browser session, linking it to current user if authenticated."""
    session_row, raw_token = create_anonymous_session(
        db,
        settings,
        user_id=current_user.id if current_user is not None else None,
    )
    set_session_cookies(
        response,
        session_row=session_row,
        raw_token=raw_token,
        settings=settings,
    )
    return SessionInfoResponse(
        session_id=session_row.id,
        thread_id=session_row.id,
        csrf_token=session_row.csrf_token,
        expires_at=session_row.expires_at,
        created_at=session_row.created_at,
    )


@router.get(
    "/sessions",
    response_model=list[SessionSummaryItem],
    summary="List accessible sessions for the current user or active browser session",
)
def read_sessions(
    db: Session = Depends(get_db),  # noqa: B008
    scope: ActorScope = Depends(get_actor_scope),  # noqa: B008
) -> list[SessionSummaryItem]:
    """Return all sessions owned by the logged-in user plus active browser session."""
    if not scope.accessible_session_ids:
        return []
    rows = (
        db.query(SessionModel)
        .filter(SessionModel.id.in_(scope.accessible_session_ids))
        .order_by(SessionModel.created_at.desc())
        .all()
    )
    return [
        SessionSummaryItem(
            session_id=row.id,
            user_id=row.user_id,
            is_current=(scope.session_id == row.id),
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            expires_at=row.expires_at,
        )
        for row in rows
    ]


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
    summary="List saved trip plans across the user's or active session's history",
)
def read_current_session_plans(
    db: Session = Depends(get_db),  # noqa: B008
    scope: ActorScope = Depends(get_actor_scope),  # noqa: B008
) -> list[TripPlanSummaryItem]:
    """Return all saved trip plans accessible to the active user or anonymous session."""
    return list_session_plans(db, scope.accessible_session_ids)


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
    clear_session_cookie(response, settings=settings)
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value="",
        httponly=False,
        samesite="lax",
        secure=settings.effective_cookie_secure,
        max_age=0,
        expires=0,
        path="/",
    )
