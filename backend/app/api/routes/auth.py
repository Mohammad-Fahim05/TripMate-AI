"""Account signup, login, logout, and current-user endpoints."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.entities import SessionModel, UserModel
from app.schemas.auth import AuthAnonymousResponse, LoginRequest, SignupRequest, UserPublic
from app.services.auth_service import (
    authenticate_user,
    clear_auth_cookie,
    create_access_token,
    get_optional_current_user,
    register_user,
    set_auth_cookie,
)
from app.services.session_service import (
    clear_session_cookie,
    get_optional_session,
    link_session_to_user_on_auth,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post(
    "/signup",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account",
)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> UserPublic:
    """Register an account, set HttpOnly JWT cookie, and claim active anonymous session."""
    user = register_user(
        db,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
    )
    active_session = get_optional_session(request, db=db, settings=settings)
    link_session_to_user_on_auth(
        db=db,
        response=response,
        active_session=active_session,
        user=user,
        settings=settings,
    )
    token = create_access_token(user_id=user.id, settings=settings)
    set_auth_cookie(response, token=token, settings=settings)
    return UserPublic.model_validate(user)


@router.post(
    "/login",
    response_model=UserPublic,
    summary="Log in with email and password",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> UserPublic:
    """Authenticate user credentials, set HttpOnly auth cookie, and link anonymous session."""
    user = authenticate_user(db, email=payload.email, password=payload.password)
    active_session = get_optional_session(request, db=db, settings=settings)
    link_session_to_user_on_auth(
        db=db,
        response=response,
        active_session=active_session,
        user=user,
        settings=settings,
    )
    token = create_access_token(user_id=user.id, settings=settings)
    set_auth_cookie(response, token=token, settings=settings)
    return UserPublic.model_validate(user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out current account",
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> None:
    """Clear HttpOnly auth cookie and detach user-linked browser session cookie."""
    clear_auth_cookie(response, settings=settings)
    active_session: SessionModel | None = get_optional_session(request, db=db, settings=settings)
    if active_session is not None and active_session.user_id is not None:
        clear_session_cookie(response, settings=settings)


@router.get(
    "/me",
    response_model=UserPublic | AuthAnonymousResponse,
    summary="Return currently signed-in user or {user: null}",
)
def auth_me(
    current_user: UserModel | None = Depends(get_optional_current_user),  # noqa: B008
) -> UserPublic | AuthAnonymousResponse:
    """Inspect current account status cleanly without emitting 401 for anonymous users."""
    if current_user is None:
        return AuthAnonymousResponse(user=None)
    return UserPublic.model_validate(current_user)
