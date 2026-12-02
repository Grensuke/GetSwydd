"""Trusted-proxy IP extraction and SlowAPI rate limiter configuration."""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.core.config import get_settings
from app.core.errors import UnauthorizedError, error_envelope
from app.core.security import ACCESS_COOKIE_NAME, decode_access_token


def get_client_ip(request: Request) -> str:
    """Extract client IP, trusting X-Forwarded-For only from configured proxy IPs."""
    settings = get_settings()
    peer_ip = request.client.host if request.client else "unknown"
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for and peer_ip in settings.trusted_proxy_ips:
        hops = [hop.strip() for hop in forwarded_for.split(",") if hop.strip()]
        for hop in reversed(hops):
            if hop not in settings.trusted_proxy_ips:
                return hop
        if hops:
            return hops[0]
    return peer_ip


def get_user_or_ip_rate_limit_key(request: Request) -> str:
    """Rate-limit by authenticated user_id from access JWT, falling back to client IP."""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if token:
        try:
            user_id = decode_access_token(token, get_settings())
            return f"user:{user_id}"
        except UnauthorizedError:
            pass
    return f"ip:{get_client_ip(request)}"


limiter = Limiter(key_func=get_client_ip)


async def handle_rate_limit_exceeded(_request: Request, exc: Exception) -> JSONResponse:
    """Return standard error envelope on HTTP 429 rate-limit hits."""
    detail = getattr(exc, "detail", "Too many requests. Please wait a moment and try again.")
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content=error_envelope(
            "RATE_LIMITED",
            "Too many requests. Please wait a moment and try again.",
            {"limit": str(detail)},
        ),
    )


RateLimitErrorType = RateLimitExceeded
