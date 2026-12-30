import { computed, ref } from 'vue'
import * as enginesApi from '@/api/engines'
import * as modelsApi from '@/api/models'
import { errorMessage } from '@/api/client'
import type {
  EngineProvider,
  EngineStatusTone,
  LocalModelInstallState,
  LocalModelStatus,
  OcrEngineConfig,
} from '@/types/ledger'

export interface OcrEngineInput {
  name: string
  provider: EngineProvider
  endpoint: string
  model: string
  apiKey: string
  clearApiKey?: boolean
  timeoutSec: number
  enabled: boolean
  note: string
}

export interface EngineStatusInfo {
  text: string
  tone: EngineStatusTone
  ready: boolean
  hint: string
}

export const ENGINE_PROVIDER_LABELS: Record<EngineProvider, string> = {
  local: '本地模型',
  cloud: '云端 API',
  custom: '自定义 HTTP',
}

export const engines = ref<OcrEngineConfig[]>([])
export const activeEngineId = ref('')
export const enginesLoaded = ref(false)
export const enginesLoading = ref(false)
export const enginesError = ref('')
export const localModelStatus = ref<LocalModelStatus | null>(null)
export const localModels = ref<LocalModelInstallState[]>([])
export const localModelsLoaded = ref(false)
export const localModelsLoading = ref(false)
export const localModelsError = ref('')

export const enabledEngines = computed(() => engines.value.filter((engine) => engine.enabled))
export const activeEngine = computed<OcrEngineConfig | null>(
  () =>
    engines.value.find((engine) => engine.id === activeEngineId.value) ??
    engines.value.find((engine) => engine.enabled) ??
    engines.value[0] ??
    null,
)
export const installingLocalModelId = computed(
  () => localModels.value.find((model) => model.status === 'installing')?.engineId ?? '',
)

function mapEngine(raw: enginesApi.ApiEngine): OcrEngineConfig {
  return {
    id: raw.id,
    name: raw.name,
    provider: raw.provider,
    endpoint: raw.endpoint,
    model: raw.model,
    timeoutSec: raw.timeout_sec,
    enabled: raw.enabled,
    builtin: raw.builtin,
    note: raw.note,
    hasKey: raw.has_key,
    status: raw.status,
    statusText: raw.status_text,
    statusHint: raw.status_hint,
  }
}

function applyResponse(response: enginesApi.ApiEnginesResponse): void {
  engines.value = response.engines.map(mapEngine)
  activeEngineId.value = response.active_engine_id
  localModelStatus.value = response.local_model
  enginesLoaded.value = true
  enginesError.value = ''
}

let pendingLoad: Promise<void> | null = null

export function loadEngines(): Promise<void> {
  if (pendingLoad) return pendingLoad
  enginesLoading.value = true
  pendingLoad = enginesApi
    .fetchEngines()
    .then((response) => {
      applyResponse(response)
    })
    .catch((error: unknown) => {
      enginesError.value = errorMessage(error)
      throw error
    })
    .finally(() => {
      enginesLoading.value = false
      pendingLoad = null
    })
  return pendingLoad
}

function buildPayload(input: OcrEngineInput, isUpdate: boolean): enginesApi.EnginePayload {
  const timeout = Math.round(Number(input.timeoutSec))
  const payload: enginesApi.EnginePayload = {
    name: input.name.trim(),
    provider: input.provider,
    endpoint: input.endpoint.trim(),
    model: input.model.trim(),
    timeout_sec: Number.isFinite(timeout) ? Math.min(600, Math.max(1, timeout)) : 60,
    enabled: input.enabled,
    note: input.note.trim(),
  }
  const apiKey = input.apiKey.trim()
  if (!isUpdate) {
    if (apiKey) payload.api_key = apiKey
  } else if (apiKey) {
    payload.api_key = apiKey
  } else if (input.clearApiKey) {
    payload.api_key = ''
  }
  return payload
}

export async function addEngine(input: OcrEngineInput): Promise<OcrEngineConfig | null> {
  const response = await enginesApi.createEngine(buildPayload(input, false))
  applyResponse(response)
  const name = input.name.trim()
  return engines.value.find((engine) => engine.name === name) ?? null
}

export async function updateEngine(
  id: string,
  input: OcrEngineInput,
): Promise<OcrEngineConfig | null> {
  const response = await enginesApi.updateEngine(id, buildPayload(input, true))
  applyResponse(response)
  return engines.value.find((engine) => engine.id === id) ?? null
}

export async function removeEngine(id: string): Promise<void> {
  applyResponse(await enginesApi.deleteEngine(id))
}

export async function setActiveEngine(id: string): Promise<void> {
  applyResponse(await enginesApi.activateEngine(id))
}

export async function resetEngines(): Promise<void> {
  applyResponse(await enginesApi.resetEngines())
}

function mapLocalModel(raw: modelsApi.ApiLocalModelState): LocalModelInstallState {
  return {
    engineId: raw.engine_id,
    name: raw.name,
    installed: raw.installed,
    status: raw.status,
    progress: raw.progress,
    phase: raw.phase,
    message: raw.message,
    error: raw.error,
    target: raw.target,
    requiredBytes: raw.required_bytes,
    bundled: raw.bundled,
  }
}

let pendingLocalModels: Promise<void> | null = null

export function loadLocalModels(): Promise<void> {
  if (pendingLocalModels) return pendingLocalModels
  localModelsLoading.value = true
  pendingLocalModels = modelsApi
    .fetchLocalModels()
    .then((response) => {
      localModels.value = response.models.map(mapLocalModel)
      localModelsLoaded.value = true
      localModelsError.value = ''
    })
    .catch((error: unknown) => {
      localModelsError.value = errorMessage(error)
      throw error
    })
    .finally(() => {
      localModelsLoading.value = false
      pendingLocalModels = null
    })
  return pendingLocalModels
}

export function localModelStateOf(engineId: string): LocalModelInstallState | null {
  return localModels.value.find((model) => model.engineId === engineId) ?? null
}

export async function installLocalModel(engineId: string): Promise<LocalModelInstallState> {
  const state = mapLocalModel(await modelsApi.installLocalModel(engineId))
  const index = localModels.value.findIndex((model) => model.engineId === engineId)
  if (index >= 0) {
    localModels.value[index] = state
  } else {
    localModels.value = [...localModels.value, state]
  }
  return state
}

export function engineStatusOf(engine: OcrEngineConfig): EngineStatusInfo {
  const install = localModelStateOf(engine.id)
  if (engine.enabled && engine.provider === 'local' && install) {
    if (install.installed) {
      return {
        text: '已就绪',
        tone: 'ready',
        ready: true,
        hint: '本地模型已安装，可用于识别',
      }
    }
    if (install.status === 'installing') {
      return {
        text: `安装中 ${install.progress}%`,
        tone: 'idle',
        ready: false,
        hint: install.phase || '正在安装本地模型',
      }
    }
    if (install.status === 'error') {
      return {
        text: '安装失败',
        tone: 'warn',
        ready: false,
        hint: install.error || '本地模型安装失败，可重试安装',
      }
    }
  }
  return {
    text: engine.statusText,
    tone: engine.status,
    ready: engine.enabled && engine.status === 'ready',
    hint: engine.statusHint,
  }
}
