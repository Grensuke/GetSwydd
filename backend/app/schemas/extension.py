"""Pydantic schemas for extension token lifecycle and extension status endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

ExtensionScope = Literal["capture:write", "apply:read", "apply:confirm"]


class ExtensionTokenCreateRequest(BaseModel):
    """Create a scoped browser extension bearer token with least-privilege defaults."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Chrome Extension", min_length=2, max_length=80)
    scopes: list[ExtensionScope] = Field(
        default=["capture:write"],
        min_length=1,
        max_length=3,
    )
    expires_days: Literal[7, 14] | None = None

    @field_validator("scopes")
    @classmethod
    def _dedupe_scopes(cls, value: list[ExtensionScope]) -> list[ExtensionScope]:
        seen: list[ExtensionScope] = []
        for scope in value:
            if scope not in seen:
                seen.append(scope)
        if not seen:
            raise ValueError("At least one extension scope is required.")
        return seen

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Token name must be at least 2 characters.")
        return cleaned


class ExtensionTokenPublic(BaseModel):
    """Non-secret metadata for a browser extension token."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    token_prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    is_active: bool


class ExtensionTokenCreateResponse(BaseModel):
    """Returned once on token creation with plaintext token shown only once."""

    model_config = ConfigDict(extra="forbid")

    token: ExtensionTokenPublic
    raw_token: str


class ExtensionTokenListResponse(BaseModel):
    """List of user's extension tokens plus policy cap."""

    model_config = ConfigDict(extra="forbid")

    items: list[ExtensionTokenPublic]
    max_active_tokens: int


class ExtensionStatusResponse(BaseModel):
    """Minimal status and daily quota response for the connected Chrome extension."""

    model_config = ConfigDict(extra="forbid")

    connected: bool = True
    user_display_name: str
    scopes: list[str]
    token_prefix: str
    expires_at: datetime
    preview_remaining_today: int
    captures_remaining_today: int


class ExtensionPairingCreateRequest(BaseModel):
    """Mint a single-use 8-char extension pairing code from Settings (cookie + CSRF)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Chrome Extension", min_length=2, max_length=80)
    scopes: list[ExtensionScope] = Field(
        default=["capture:write"],
        min_length=1,
        max_length=3,
    )

    @field_validator("scopes")
    @classmethod
    def _dedupe_scopes(cls, value: list[ExtensionScope]) -> list[ExtensionScope]:
        seen: list[ExtensionScope] = []
        for scope in value:
            if scope not in seen:
                seen.append(scope)
        if not seen:
            raise ValueError("At least one extension scope is required.")
        return seen

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Token name must be at least 2 characters.")
        return cleaned


class ExtensionPairingCreateResponse(BaseModel):
    """Short-lived single-use 8-char pairing code returned once in Settings."""

    model_config = ConfigDict(extra="forbid")

    pairing_code: str
    expires_at: datetime
    expires_in_seconds: int
    scopes: list[str]
    token_expires_days: int


class ExtensionPairingExchangeRequest(BaseModel):
    """Exchange a single-use 8-char pairing code for a scoped extension bearer token."""

    model_config = ConfigDict(extra="forbid")

    pairing_code: str = Field(min_length=8, max_length=16)
