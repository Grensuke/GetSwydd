"""Authentication and email verification REST endpoints."""

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user
from app.core.config import Settings, get_settings
from app.core.errors import ValidationDomainError
from app.core.rate_limit import limiter
from app.core.security import (
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    require_csrf,
    set_auth_cookies,
)
from app.db.models.user import User
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_db_session
from app.schemas.auth import (
    AuthSessionResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SignupRequest,
    VerifyEmailRequest,
)
from app.services.auth_service import AuthService
from app.services.email_service import EmailService

router = APIRouter(prefix="/auth", tags=["auth"])


def _auth_service(session: AsyncSession, settings: Settings) -> AuthService:
    return AuthService(UserRepository(session), settings)


@router.post(
    "/signup",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute")
async def signup(
    request: Request,
    response: Response,
    payload: SignupRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Register a student account, set session cookies, and send verification email."""
    del request
    result = await _auth_service(session, settings).signup(payload)
    set_auth_cookies(
        response,
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        settings=settings,
    )
    email_svc = EmailService(settings)
    background_tasks.add_task(
        email_svc.send_verification_email,
        user_id=result.user.id,
        to_email=str(result.user.email),
        full_name=result.user.full_name,
        raw_token=result.raw_verify_token,
        ui_language=result.user.ui_language,
    )
    return AuthSessionResponse(
        user=result.user,
        message="Account created. Check your inbox to verify your email.",
    )


@router.post(
    "/login",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("15/minute")
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Authenticate with email and password and issue session cookies."""
    del request
    tokens = await _auth_service(session, settings).login(
        email=str(payload.email),
        password=payload.password,
    )
    set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        settings=settings,
    )
    return AuthSessionResponse(user=tokens.user, message="Signed in successfully.")


@router.post(
    "/refresh",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute")
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Rotate refresh cookie and issue a fresh access cookie."""
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    tokens = await _auth_service(session, settings).refresh_session(raw_refresh)
    set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        settings=settings,
    )
    return AuthSessionResponse(user=tokens.user, message="Session refreshed.")


@router.post(
    "/logout",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
async def logout(
    request: Request,
    response: Response,
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Revoke refresh token family and clear all auth cookies."""
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    await _auth_service(session, settings).logout(
        raw_refresh,
        user_id=user.id if user else None,
    )
    clear_auth_cookies(response, settings=settings)
    return MessageResponse(message="Signed out.")


@router.post(
    "/verify-email",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
async def verify_email(
    payload: VerifyEmailRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Verify a user's email address from a one-time token."""
    await _auth_service(session, settings).verify_email(payload.token)
    return MessageResponse(message="Email verified. Notifications are now enabled.")


@router.post(
    "/resend-verification",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute")
async def resend_verification(
    request: Request,
    payload: ResendVerificationRequest,
    background_tasks: BackgroundTasks,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Resend email verification link (rate-limited per IP and per email)."""
    del request
    target_email = (
        current_user.email if current_user else (str(payload.email) if payload.email else "")
    )
    if not target_email:
        raise ValidationDomainError(
            "Please provide your email address to resend the verification link.",
            details={"field": "email"},
        )

    prepared = await _auth_service(session, settings).prepare_resend_verification(
        target_email=target_email
    )
    if prepared is not None:
        user, raw_token = prepared
        email_svc = EmailService(settings)
        background_tasks.add_task(
            email_svc.send_verification_email,
            user_id=user.id,
            to_email=user.email,
            full_name=user.full_name,
            raw_token=raw_token,
            ui_language=user.ui_language,
        )
    return MessageResponse(
        message="If that account exists and is unverified, a verification email is on its way."
    )


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("5/minute")
async def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Initiate a one-time password reset email without revealing account existence."""
    del request
    prepared = await _auth_service(session, settings).prepare_forgot_password(
        email=str(payload.email)
    )
    if prepared is not None:
        user, raw_token = prepared
        email_svc = EmailService(settings)
        background_tasks.add_task(
            email_svc.send_password_reset_email,
            user_id=user.id,
            to_email=user.email,
            full_name=user.full_name,
            raw_token=raw_token,
            ui_language=user.ui_language,
        )
    return MessageResponse(
        message="If an account matches that email, a password reset link has been sent."
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute")
async def reset_password(
    request: Request,
    response: Response,
    payload: ResetPasswordRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Consume a one-time reset token, update password, and clear session cookies."""
    del request
    await _auth_service(session, settings).reset_password(
        raw_token=payload.token,
        new_password=payload.new_password,
    )
    clear_auth_cookies(response, settings=settings)
    return MessageResponse(message="Password updated. Please log in with your new password.")
