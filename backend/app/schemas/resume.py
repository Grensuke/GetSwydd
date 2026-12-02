"""Pydantic v2 response schemas for resume upload, status, and extracted text."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

ResumeStatus = Literal["uploaded", "parsing", "parsed", "needs_review", "confirmed", "failed"]
ExtractionMethod = Literal["pdfplumber", "docx", "multimodal"]


class ResumePublic(BaseModel):
    """Summary metadata for a stored resume version."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    original_filename: str
    mime_type: str
    size_bytes: int
    extraction_method: ExtractionMethod | None
    status: ResumeStatus
    error_code: str | None
    error_message: str | None
    version_number: int
    is_active: bool
    uploaded_at: datetime
    updated_at: datetime
    extracted_char_count: int | None = None


class ResumeDetail(ResumePublic):
    """Detailed resume view including sanitized extracted plain text."""

    extracted_text: str | None = None
