from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import EnginePayload, EnginesResponse
from app.services.engines import (
    EngineError,
    activate_engine,
    build_engines_response,
    create_engine,
    delete_engine,
    reset_engines,
    update_engine,
)

router = APIRouter(prefix="/engines", tags=["识别引擎"])


def _to_http(exc: EngineError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=EnginesResponse, summary="引擎列表、状态与当前引擎")
def list_engines(db: Session = Depends(get_db)) -> EnginesResponse:
    return build_engines_response(db)


@router.post(
    "",
    response_model=EnginesResponse,
    status_code=201,
    summary="新增自定义引擎",
)
def create_engine_endpoint(
    payload: EnginePayload,
    db: Session = Depends(get_db),
) -> EnginesResponse:
    try:
        return create_engine(db, payload)
    except EngineError as exc:
        raise _to_http(exc) from exc


@router.put("/{engine_id}", response_model=EnginesResponse, summary="更新引擎配置")
def update_engine_endpoint(
    engine_id: str,
    payload: EnginePayload,
    db: Session = Depends(get_db),
) -> EnginesResponse:
    try:
        return update_engine(db, engine_id, payload)
    except EngineError as exc:
        raise _to_http(exc) from exc


@router.delete("/{engine_id}", response_model=EnginesResponse, summary="删除自定义引擎")
def delete_engine_endpoint(
    engine_id: str,
    db: Session = Depends(get_db),
) -> EnginesResponse:
    try:
        return delete_engine(db, engine_id)
    except EngineError as exc:
        raise _to_http(exc) from exc


@router.post(
    "/{engine_id}/activate",
    response_model=EnginesResponse,
    summary="设为当前识别引擎",
)
def activate_engine_endpoint(
    engine_id: str,
    db: Session = Depends(get_db),
) -> EnginesResponse:
    try:
        return activate_engine(db, engine_id)
    except EngineError as exc:
        raise _to_http(exc) from exc


@router.post("/reset", response_model=EnginesResponse, summary="恢复默认引擎")
def reset_engines_endpoint(db: Session = Depends(get_db)) -> EnginesResponse:
    return reset_engines(db)
