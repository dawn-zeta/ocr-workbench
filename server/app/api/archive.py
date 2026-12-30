from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import ArchiveRunPayload, ArchiveRunResponse, ArchiveSettingsOut, ArchiveSettingsPayload
from app.services.archive import build_archive_settings, run_archive, update_archive_settings

router = APIRouter(prefix="/archive", tags=["归档"])


@router.get("/settings", response_model=ArchiveSettingsOut, summary="读取归档设置")
def get_archive_settings_endpoint(db: Session = Depends(get_db)) -> ArchiveSettingsOut:
    return build_archive_settings(db)


@router.put("/settings", response_model=ArchiveSettingsOut, summary="更新归档设置")
def update_archive_settings_endpoint(
    payload: ArchiveSettingsPayload,
    db: Session = Depends(get_db),
) -> ArchiveSettingsOut:
    return update_archive_settings(db, payload)


@router.post("/run", response_model=ArchiveRunResponse, summary="执行到期检查或立即归档")
def run_archive_endpoint(
    payload: ArchiveRunPayload,
    db: Session = Depends(get_db),
) -> ArchiveRunResponse:
    return run_archive(db, force=payload.force)
