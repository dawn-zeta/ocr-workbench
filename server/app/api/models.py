from fastapi import APIRouter, HTTPException

from app.schemas import LocalModelInstallRequest, LocalModelState, LocalModelsResponse
from app.services.model_installer import (
    ModelInstallError,
    get_local_models_response,
    start_local_model_install,
)

router = APIRouter(prefix="/models", tags=["本地模型"])


@router.get("/local", response_model=LocalModelsResponse, summary="本地模型安装状态")
def list_local_models() -> LocalModelsResponse:
    return get_local_models_response()


@router.post(
    "/local/install",
    response_model=LocalModelState,
    status_code=202,
    summary="一键安装本地模型",
)
def install_local_model(payload: LocalModelInstallRequest) -> LocalModelState:
    try:
        return start_local_model_install(payload.engine_id.strip())
    except ModelInstallError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
