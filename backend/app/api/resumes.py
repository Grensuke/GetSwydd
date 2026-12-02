"""Resume upload, status, text retrieval, reactivation, and delete REST endpoints."""

from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.resume_repo import ResumeRepository
from app.db.session import get_db_session, get_session_factory
from app.llm.router import LLMRouter
from app.schemas.auth import MessageResponse
from app.schemas.resume import ResumeDetail, ResumePublic
from app.services.resume_service import ResumeService, process_resume_extraction
from app.storage.local import LocalDiskStorage

router = APIRouter(prefix="/resumes", tags=["resumes"])


def get_storage_backend(settings: Settings = Depends(get_settings)) -> LocalDiskStorage:
    """Provide configured StorageBackend instance."""
    return LocalDiskStorage(settings.storage_path)


def get_resume_session_factory() -> async_sessionmaker[AsyncSession]:
    """Provide async session factory for background extraction tasks."""
    return get_session_factory()


def get_llm_router_override() -> LLMRouter | None:
    """Optional FastAPI dependency hook for injecting a Fake/custom LLMRouter in tests."""
    return None


def _resume_service(
    session: AsyncSession,
    storage: LocalDiskStorage,
    settings: Settings,
) -> ResumeService:
    return ResumeService(ResumeRepository(session), storage, settings)


@router.post(
    "",
    response_model=ResumePublic,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute")
async def upload_resume(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    llm_router: LLMRouter | None = Depends(get_llm_router_override),
    settings: Settings = Depends(get_settings),
) -> ResumePublic:
    """Accept PDF/DOCX upload, persist safely, and extract text asynchronously."""
    del request
    file_bytes = await file.read()
    service = _resume_service(session, storage, settings)
    created = await service.upload_resume(
        user_id=current_user.id,
        filename=file.filename,
        data=file_bytes,
    )
    background_tasks.add_task(
        process_resume_extraction,
        resume_id=created.id,
        session_factory=session_factory,
        storage=storage,
        settings=settings,
        llm_router=llm_router,
        activate_on_success=True,
    )
    return created


@router.get("", response_model=list[ResumePublic])
async def list_resumes(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> list[ResumePublic]:
    """List all stored resume versions owned by the authenticated student."""
    return await _resume_service(session, storage, settings).list_resumes(current_user.id)


@router.get("/{resume_id}", response_model=ResumeDetail)
async def get_resume_detail(
    resume_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> ResumeDetail:
    """Fetch metadata and sanitized extracted text for a single owned resume."""
    return await _resume_service(session, storage, settings).get_resume_detail(
        user_id=current_user.id,
        resume_id=resume_id,
    )


@router.post(
    "/{resume_id}/reparse",
    response_model=ResumePublic,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute")
async def reparse_resume(
    request: Request,
    resume_id: UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    llm_router: LLMRouter | None = Depends(get_llm_router_override),
    settings: Settings = Depends(get_settings),
) -> ResumePublic:
    """Re-run text extraction for an owned resume version."""
    del request
    updated = await _resume_service(session, storage, settings).queue_reparse(
        user_id=current_user.id,
        resume_id=resume_id,
    )
    background_tasks.add_task(
        process_resume_extraction,
        resume_id=updated.id,
        session_factory=session_factory,
        storage=storage,
        settings=settings,
        llm_router=llm_router,
        activate_on_success=False,
    )
    return updated


@router.post(
    "/{resume_id}/reactivate",
    response_model=ResumePublic,
    dependencies=[Depends(require_csrf)],
)
async def reactivate_resume(
    resume_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> ResumePublic:
    """Set an older parsed resume version back as active."""
    return await _resume_service(session, storage, settings).reactivate_resume(
        user_id=current_user.id,
        resume_id=resume_id,
    )


@router.delete(
    "/{resume_id}",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
async def delete_resume(
    resume_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Delete an owned resume row and remove its stored binary."""
    await _resume_service(session, storage, settings).delete_resume(
        user_id=current_user.id,
        resume_id=resume_id,
    )
    return MessageResponse(message="Resume deleted.")
