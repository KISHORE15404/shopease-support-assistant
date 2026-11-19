"""Process health endpoint."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings, get_settings

router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    version: str
    llm_provider: str
    kb_docs_count: int


@router.get("/health", response_model=HealthResponse, tags=["operations"])
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    directory = settings.resolved_kb_dir
    count = sum(1 for path in directory.rglob("*.md") if path.is_file()) if directory.is_dir() else 0
    return HealthResponse(
        status="ok",
        version=settings.app_version,
        llm_provider=settings.llm_provider,
        kb_docs_count=count,
    )
