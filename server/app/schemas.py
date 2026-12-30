from typing import Literal

from pydantic import BaseModel, Field

EngineProvider = Literal["local", "cloud", "custom"]
EngineTone = Literal["ready", "idle", "warn"]
LocalModelInstallStatus = Literal["installed", "missing", "installing", "error"]
AmountMode = Literal["exclusive", "inclusive"]
DocumentStatus = Literal["pending", "calculated"]
ArchiveCycle = Literal["monthly", "yearly"]
OcrTaskStatus = Literal["queued", "running", "done", "failed", "cancelled"]
OcrBatchStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class LocalModelStatus(BaseModel):
    installed: bool
    path: str
    reason: str


class EnginePayload(BaseModel):
    name: str = ""
    provider: EngineProvider = "custom"
    endpoint: str = ""
    model: str = ""
    api_key: str | None = None
    timeout_sec: int = 60
    enabled: bool = True
    note: str = ""


class EngineOut(BaseModel):
    id: str
    name: str
    provider: EngineProvider
    endpoint: str
    model: str
    timeout_sec: int
    enabled: bool
    builtin: bool
    note: str
    has_key: bool
    status: EngineTone
    status_text: str
    status_hint: str


class EnginesResponse(BaseModel):
    engines: list[EngineOut]
    active_engine_id: str
    enabled_count: int
    total_count: int
    local_model: LocalModelStatus


class LocalModelState(BaseModel):
    engine_id: str
    name: str
    installed: bool
    status: LocalModelInstallStatus
    progress: int = 0
    phase: str = ""
    message: str = ""
    error: str = ""
    target: str = ""
    required_bytes: int = 0
    bundled: bool = False


class LocalModelsResponse(BaseModel):
    models: list[LocalModelState]
    installing_engine_id: str = ""


class LocalModelInstallRequest(BaseModel):
    engine_id: str = ""


class DocumentItemPayload(BaseModel):
    id: str | None = None
    name: str = ""
    spec: str = ""
    unit: str = ""
    qty: str = "0"
    unit_price: str = "0"
    tax_rate: str = ""
    remark: str = ""
    recognized_amount: int | None = None
    diff_confirmed: bool = False


class DocumentPayload(BaseModel):
    batch_id: str = ""
    filename: str = ""
    source_label: str = ""
    company_name: str = ""
    customer_name: str = ""
    doc_no: str = ""
    doc_date: str = ""
    default_tax_rate: str | None = None
    formula_id: str = "standard"
    amount_mode: AmountMode = "exclusive"
    status: DocumentStatus = "pending"
    recognized_total: int | None = None
    total_diff_confirmed: bool = False
    raw_output: str = ""
    raw_engine_name: str = ""
    duplicate_ignored_with: list[str] = Field(default_factory=list)
    items: list[DocumentItemPayload] = Field(default_factory=list)
    image_data_url: str | None = None


class DocumentItemOut(BaseModel):
    id: str
    name: str
    spec: str
    unit: str
    qty: str
    unit_price: str
    amount: int
    recognized_amount: int | None
    tax_rate: str
    diff_confirmed: bool
    remark: str


class DocumentOut(BaseModel):
    id: str
    batch_id: str
    filename: str
    source_label: str
    image_url: str
    company_name: str
    customer_name: str
    doc_no: str
    doc_date: str
    default_tax_rate: str
    formula_id: str
    amount_mode: AmountMode
    status: DocumentStatus
    subtotal: int
    tax: int
    total: int
    recognized_total: int | None
    total_diff_confirmed: bool
    raw_output: str
    raw_engine_name: str
    calculated_at: str | None
    archived_at: str | None
    duplicate_ignored_with: list[str]
    created_at: str
    updated_at: str
    items: list[DocumentItemOut]


class DocumentListResponse(BaseModel):
    documents: list[DocumentOut]


class OcrTableOut(BaseModel):
    cells: list[list[str]] = Field(default_factory=list)


class OcrTaskResultOut(BaseModel):
    markdown: str = ""
    tables: list[OcrTableOut] = Field(default_factory=list)
    raw_text: str = ""
    engine_name: str = ""


class OcrTaskBrief(BaseModel):
    task_id: str
    filename: str
    status: OcrTaskStatus


class OcrTaskOut(BaseModel):
    task_id: str
    filename: str
    status: OcrTaskStatus
    elapsed_ms: int | None = None
    result: OcrTaskResultOut | None = None
    error: str | None = None


class OcrBatchCreateResponse(BaseModel):
    batch_id: str
    tasks: list[OcrTaskBrief]


class OcrBatchOut(BaseModel):
    batch_id: str
    status: OcrBatchStatus
    done: int
    total: int
    tasks: list[OcrTaskOut]


class ArchiveSettingsPayload(BaseModel):
    enabled: bool = True
    cycle: ArchiveCycle = "monthly"
    month: int = 1
    day: int = 1


class ArchiveSettingsOut(BaseModel):
    enabled: bool
    cycle: ArchiveCycle
    month: int
    day: int
    last_checked_at: str
    last_archive_at: str | None


class ArchiveRunPayload(BaseModel):
    force: bool = False


class ArchiveRunResponse(BaseModel):
    archived_count: int
    settings: ArchiveSettingsOut
