"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import SQLAlchemyError

from app.api.admin import router as admin_router
from app.api.apply_kit import router as apply_kit_router
from app.api.auth import router as auth_router
from app.api.captures import router as captures_router
from app.api.extension_apply_kit import router as extension_apply_kit_router
from app.api.extension_captures import router as extension_captures_router
from app.api.extension_tokens import pair_router as extension_pair_router
from app.api.extension_tokens import router as extension_tokens_router
from app.api.gmail import router as gmail_router
from app.api.health import router as health_router
from app.api.jobs import router as jobs_router
from app.api.matches import router as matches_router
from app.api.me import router as me_router
from app.api.notifications import router as notifications_router
from app.api.preferences import router as preferences_router
from app.api.profiles import profile_router, skills_router
from app.api.resumes import router as resumes_router
from app.api.search import router as search_router
from app.api.search import saved_router as saved_searches_router
from app.api.tailoring import router as tailoring_router
from app.api.tracker import router as tracker_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger, request_id_ctx
from app.core.rate_limit import handle_rate_limit_exceeded, limiter
from app.core.upload_limit import UploadSizeLimitMiddleware
from app.db.session import get_engine, get_session_factory
from app.services.match_service import recover_stuck_match_runs_on_startup
from app.services.resume_service import recover_stuck_resumes_on_startup

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate production security, recover interrupted resumes, and dispose DB engine."""
    settings = get_settings()
    settings.assert_production_security()
    configure_logging(settings.log_level)
    if settings.app_env == "production" and not settings.trusted_proxy_ips:
        logger.warning(
            "TRUSTED_PROXY_IPS is empty in production; all clients behind a reverse proxy "
            "will share IP-based rate limits until trusted proxy IPs are configured."
        )
    try:
        recovered = await recover_stuck_resumes_on_startup(get_session_factory())
        if recovered:
            logger.warning(
                "Recovered interrupted resume extraction jobs on startup",
                extra={"extra_fields": {"recovered_count": recovered}},
            )
        recovered_matches = await recover_stuck_match_runs_on_startup(get_session_factory())
        if recovered_matches:
            logger.warning(
                "Recovered interrupted match runs on startup",
                extra={"extra_fields": {"recovered_count": recovered_matches}},
            )
    except SQLAlchemyError:
        logger.warning("Skipping startup recovery sweeps; database not ready.")
    logger.info("GetSwydd backend starting", extra={"extra_fields": {"env": settings.app_env}})
    yield
    await get_engine().dispose()
    logger.info("GetSwydd backend stopped")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()
    settings.assert_production_security()
    app = FastAPI(
        title="GetSwydd API",
        version="0.1.0",
        docs_url="/api/docs" if settings.app_env != "production" else None,
        openapi_url="/api/v1/openapi.json" if settings.app_env != "production" else None,
        lifespan=lifespan,
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, handle_rate_limit_exceeded)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[*settings.allowed_origins, *settings.extension_allowed_origins],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Requested-With", "Authorization"],
    )

    @app.middleware("http")
    async def attach_request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid4())
        token = request_id_ctx.set(req_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault(
                "Permissions-Policy",
                "camera=(), microphone=(), geolocation=()",
            )
            if (
                request.url.path.startswith("/api/v1/auth")
                or request.url.path.startswith("/api/v1/me")
                or request.url.path.startswith("/api/v1/extension")
                or request.url.path.startswith("/api/v1/apply-answers")
                or request.url.path.startswith("/api/v1/applications")
                or request.url.path.startswith("/api/v1/search")
                or request.url.path.startswith("/api/v1/saved-searches")
                or request.url.path.endswith("/apply-kit")
                or "/apply-kit/" in request.url.path
                or request.url.path.endswith("/gmail")
                or "/gmail/" in request.url.path
                or request.url.path.startswith("/api/v1/tracker")
                or request.url.path.startswith("/api/v1/admin")
                or request.url.path.endswith("/tailor")
                or request.url.path.endswith("/interview-prep")
            ):
                response.headers.setdefault("Cache-Control", "no-store")
            return response
        finally:
            request_id_ctx.reset(token)

    # Register outermost so oversized uploads reject before multipart body parsing.
    app.add_middleware(UploadSizeLimitMiddleware)

    register_exception_handlers(app)
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(me_router, prefix="/api/v1")
    app.include_router(resumes_router, prefix="/api/v1")
    app.include_router(profile_router, prefix="/api/v1")
    app.include_router(skills_router, prefix="/api/v1")
    app.include_router(preferences_router, prefix="/api/v1")
    app.include_router(matches_router, prefix="/api/v1")
    app.include_router(search_router, prefix="/api/v1")
    app.include_router(saved_searches_router, prefix="/api/v1")
    app.include_router(jobs_router, prefix="/api/v1")
    app.include_router(captures_router, prefix="/api/v1")
    app.include_router(extension_tokens_router, prefix="/api/v1")
    app.include_router(extension_pair_router, prefix="/api/v1")
    app.include_router(extension_captures_router, prefix="/api/v1")
    app.include_router(extension_apply_kit_router, prefix="/api/v1")
    app.include_router(notifications_router, prefix="/api/v1")
    app.include_router(apply_kit_router, prefix="/api/v1")
    app.include_router(gmail_router, prefix="/api/v1")
    app.include_router(tailoring_router, prefix="/api/v1")
    app.include_router(tracker_router, prefix="/api/v1")
    app.include_router(admin_router, prefix="/api/v1")
    return app


app = create_app()
