"""Pre-parse ASGI middleware enforcing upload request size limits."""

import json
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.errors import error_envelope


class _BodyTooLargeError(Exception):
    """Internal signal raised when streamed request body crosses limit."""


class UploadSizeLimitMiddleware:
    """Reject oversized resume uploads with 413 before FastAPI parses multipart bodies."""

    def __init__(self, app: ASGIApp, *, path_prefix: str = "/api/v1/resumes") -> None:
        self.app = app
        self.path_prefix = path_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Inspect Content-Length and streamed byte count on POST resume uploads."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "")).rstrip("/")
        settings = get_settings()
        is_resume_upload = method == "POST" and path == self.path_prefix
        is_profile_update = method == "PUT" and path == "/api/v1/profile"
        if not is_resume_upload and not is_profile_update:
            await self.app(scope, receive, send)
            return

        if is_resume_upload:
            max_bytes = (
                settings.max_upload_mb * 1024 * 1024 + settings.upload_multipart_overhead_bytes
            )
        else:
            max_bytes = settings.max_profile_update_bytes

        headers_dict = {
            k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])
        }
        content_length_raw = headers_dict.get("content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw)
            except ValueError:
                content_length = -1
            if content_length > max_bytes:
                await self._send_413(
                    send,
                    max_upload_mb=settings.max_upload_mb,
                    is_profile_update=is_profile_update,
                    max_profile_bytes=max_bytes,
                )
                return

        total_bytes = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal total_bytes, exceeded
            message = await receive()
            if message["type"] == "http.request":
                chunk: bytes = message.get("body", b"")
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    exceeded = True
                    raise _BodyTooLargeError()
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            # Suppress any downstream 400 if Starlette swallowed _BodyTooLargeError
            if exceeded:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLargeError:
            exceeded = True

        if exceeded and not response_started:
            await self._send_413(
                send,
                max_upload_mb=settings.max_upload_mb,
                is_profile_update=is_profile_update,
                max_profile_bytes=max_bytes,
            )

    @staticmethod
    async def _send_413(
        send: Send,
        max_upload_mb: int,
        *,
        is_profile_update: bool = False,
        max_profile_bytes: int = 262_144,
    ) -> None:
        if is_profile_update:
            payload: dict[str, Any] = error_envelope(
                "PROFILE_PAYLOAD_TOO_LARGE",
                f"Profile update payload exceeds the {max_profile_bytes // 1024} KB limit.",
                {"max_bytes": max_profile_bytes},
            )
        else:
            payload = error_envelope(
                "FILE_TOO_LARGE",
                f"Resume file exceeds the {max_upload_mb} MB upload limit.",
                {"max_upload_mb": max_upload_mb},
            )
        body = json.dumps(payload).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
