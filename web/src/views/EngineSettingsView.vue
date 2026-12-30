<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { errorMessage } from '@/api/client'
import {
  ENGINE_PROVIDER_LABELS,
  activeEngine,
  activeEngineId,
  addEngine,
  enabledEngines,
  engineStatusOf,
  engines,
  enginesError,
  enginesLoaded,
  enginesLoading,
  installLocalModel,
  installingLocalModelId,
  loadEngines,
  loadLocalModels,
  localModelStateOf,
  localModels,
  removeEngine,
  resetEngines,
  setActiveEngine,
  updateEngine,
} from '@/store/engines'
import type { OcrEngineInput } from '@/store/engines'
import { activePage } from '@/store/ledger'
import type {
  EngineProvider,
  LocalModelInstallState,
  OcrEngineConfig,
} from '@/types/ledger'

const providerOptions: Array<{ value: EngineProvider; label: string; hint: string }> = [
  { value: 'local', label: '本地模型', hint: '本机运行的模型，模型名称必填（内置四档本地引擎已接入真实推理，自定义本地模型待接入）' },
  { value: 'cloud', label: '云端 API', hint: '百度智能云 PaddleOCR-VL 文档解析接口，接口地址与 API Key 必填' },
  { value: 'custom', label: '自定义 HTTP', hint: '任意 OCR HTTP 接口，填写接口地址与模型名称（真实识别待接入）' },
]

function createBlankForm(provider: EngineProvider = 'custom'): OcrEngineInput {
  return {
    name: '',
    provider,
    endpoint: '',
    model: '',
    apiKey: '',
    clearApiKey: false,
    timeoutSec: provider === 'local' ? 120 : provider === 'cloud' ? 120 : 60,
    enabled: true,
    note: '',
  }
}

const editingId = ref<string | null>(null)
const actionBusy = ref(false)
const installSubmittingId = ref('')
const form = reactive<OcrEngineInput>(createBlankForm())
const previousModelStatuses = new Map<string, string>()
let pollTimer: number | null = null

const editingEngine = computed(
  () => engines.value.find((engine) => engine.id === editingId.value) ?? null,
)
const isEditing = computed(() => editingId.value !== null)
const formTitle = computed(() =>
  editingEngine.value ? `编辑引擎：${editingEngine.value.name}` : '新增自定义引擎',
)
const providerHint = computed(
  () => providerOptions.find((option) => option.value === form.provider)?.hint ?? '',
)
const endpointRequired = computed(() => form.provider !== 'local')
const endpointPlaceholder = computed(() => {
  if (form.provider === 'local') return '本地模型无需接口地址'
  if (form.provider === 'cloud') {
    return 'https://aip.baidubce.com/rest/2.0/brain/online/v2/paddle-vl-parser/task（必填）'
  }
  return 'https://your-ocr-service.example/ocr（必填）'
})
const endpointHint = computed(() => {
  if (form.provider === 'cloud') {
    return '配置保存到后端持久化；默认地址为百度智能云 PaddleOCR-VL 文档解析任务提交接口，保存后可直接用于发起识别'
  }
  return '配置保存到后端持久化；内置四档本地引擎与百度云端引擎可发起真实识别，自定义 HTTP / 自定义本地模型待接入'
})
const modelPlaceholder = computed(() => {
  if (form.provider === 'local') return '例如 PaddleOCR-VL-1.8'
  if (form.provider === 'cloud') return '例如 PaddleOCR-VL-1.8'
  return '例如 my-ocr-v1'
})
const keyPlaceholder = computed(() => {
  if (isEditing.value && editingEngine.value?.hasKey) {
    return '已保存密钥（不展示）；留空保持不变，输入新值可覆盖'
  }
  if (form.provider === 'local') return '可选，本机服务需要鉴权时填写'
  if (form.provider === 'cloud') return '必填：千帆 API Key（bce-v3/...）或 API Key:Secret Key'
  return '可选，接口鉴权密钥 / Token'
})
const keyHint = computed(() => {
  const savedPrefix =
    isEditing.value && editingEngine.value?.hasKey
      ? form.clearApiKey && !form.apiKey.trim()
        ? '保存后将清除服务端已保存的 API Key。'
        : '该引擎已在服务端保存 API Key（不回传明文）；留空保持原密钥，输入新值则覆盖，勾选下方可清除。'
      : ''
  if (form.provider === 'cloud') {
    const formatHint =
      '百度智能云鉴权支持千帆 API Key（形如 bce-v3/...），或 OCR 应用的「API Key:Secret Key」（英文冒号连接，服务端自动换取 access_token）；密钥仅保存在服务端，不回传明文。'
    return `${savedPrefix}${formatHint}`
  }
  if (savedPrefix) return savedPrefix
  return 'API Key 由后端服务保存，页面与接口均不返回明文；不需要鉴权可留空。'
})
const activeEngineDisplayName = computed(() => {
  if (activeEngine.value) return activeEngine.value.name
  if (enginesLoading.value && !enginesLoaded.value) return '加载中…'
  if (enginesError.value && !enginesLoaded.value) return '后端未连接'
  return '未配置引擎'
})
const activeStatus = computed(() => {
  const engine = activeEngine.value
  if (!engine) {
    if (enginesLoading.value && !enginesLoaded.value) {
      return {
        text: '加载中',
        tone: 'idle' as const,
        ready: false,
        hint: '正在从后端加载引擎配置',
      }
    }
    if (enginesError.value && !enginesLoaded.value) {
      return {
        text: '后端未连接',
        tone: 'warn' as const,
        ready: false,
        hint: enginesError.value,
      }
    }
    return {
      text: '未配置',
      tone: 'idle' as const,
      ready: false,
      hint: '尚未添加识别引擎，请在新增表单中配置',
    }
  }
  return engineStatusOf(engine)
})

onMounted(() => {
  void initEngineSettings()
})

onUnmounted(stopPolling)

async function initEngineSettings(): Promise<void> {
  await Promise.allSettled([loadEngines(), loadLocalModels()])
  for (const model of localModels.value) {
    previousModelStatuses.set(model.engineId, model.status)
  }
  if (localModels.value.some((model) => model.status === 'installing')) startPolling()
}

function stopPolling(): void {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPolling(): void {
  if (pollTimer !== null) return
  pollTimer = window.setInterval(() => {
    void pollLocalModels()
  }, 600)
}

async function pollLocalModels(): Promise<void> {
  try {
    await loadLocalModels()
  } catch {
    return
  }
  let finishedAny = false
  for (const model of localModels.value) {
    const previous = previousModelStatuses.get(model.engineId)
    if (previous === 'installing') {
      if (model.installed) {
        ElMessage.success(`「${model.name}」本地模型安装完成，引擎已就绪`)
        finishedAny = true
      } else if (model.status === 'error') {
        ElMessage.error(`「${model.name}」安装失败：${model.error || '请稍后重试'}`)
      }
    }
    previousModelStatuses.set(model.engineId, model.status)
  }
  if (finishedAny) void loadEngines().catch(() => {})
  if (!localModels.value.some((model) => model.status === 'installing')) stopPolling()
}

function modelOf(engine: OcrEngineConfig): LocalModelInstallState | null {
  return localModelStateOf(engine.id)
}

function isInstallPanelVisible(engine: OcrEngineConfig): boolean {
  const state = modelOf(engine)
  return engine.provider === 'local' && Boolean(state) && !state?.installed
}

function isModelInstalling(engine: OcrEngineConfig): boolean {
  return modelOf(engine)?.status === 'installing'
}

function isModelFailed(engine: OcrEngineConfig): boolean {
  return modelOf(engine)?.status === 'error'
}

function modelInstallDisabled(engine: OcrEngineConfig): boolean {
  if (installSubmittingId.value === engine.id) return true
  if (installingLocalModelId.value) return true
  return installSubmittingId.value !== ''
}

function formatModelSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '未知大小'
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
  return `${Math.round(bytes / 1024 / 1024)} MB`
}

async function handleInstallModel(engine: OcrEngineConfig): Promise<void> {
  if (installSubmittingId.value) return
  if (installingLocalModelId.value) {
    ElMessage.warning('已有本地模型正在安装，请等待当前任务完成')
    return
  }
  installSubmittingId.value = engine.id
  try {
    const state = await installLocalModel(engine.id)
    previousModelStatuses.set(engine.id, state.status)
    if (state.installed) {
      ElMessage.success(`「${engine.name}」本地模型安装完成，引擎已就绪`)
      await loadEngines().catch(() => {})
      return
    }
    if (state.status === 'error') {
      ElMessage.error(`「${engine.name}」安装失败：${state.error || '请稍后重试'}`)
      await loadEngines().catch(() => {})
      return
    }
    if (state.status === 'installing') startPolling()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    installSubmittingId.value = ''
  }
}

function resetForm(): void {
  editingId.value = null
  Object.assign(form, createBlankForm())
}

function startCreate(provider: EngineProvider = 'custom'): void {
  editingId.value = null
  Object.assign(form, createBlankForm(provider))
}

function startEdit(engine: OcrEngineConfig): void {
  editingId.value = engine.id
  Object.assign(form, {
    name: engine.name,
    provider: engine.provider,
    endpoint: engine.endpoint,
    model: engine.model,
    apiKey: '',
    clearApiKey: false,
    timeoutSec: engine.timeoutSec,
    enabled: engine.enabled,
    note: engine.note,
  })
}

function toInput(engine: OcrEngineConfig): OcrEngineInput {
  return {
    name: engine.name,
    provider: engine.provider,
    endpoint: engine.endpoint,
    model: engine.model,
    apiKey: '',
    clearApiKey: false,
    timeoutSec: engine.timeoutSec,
    enabled: engine.enabled,
    note: engine.note,
  }
}

function validateForm(): string | null {
  const name = form.name.trim()
  if (!name) return '请填写引擎名称'
  if (
    engines.value.some(
      (engine) =>
        engine.id !== editingId.value && engine.name.trim().toLowerCase() === name.toLowerCase(),
    )
  ) {
    return `已存在名为「${name}」的引擎，请更换名称`
  }
  const timeout = Number(form.timeoutSec)
  if (!Number.isFinite(timeout) || timeout < 1 || timeout > 600) {
    return '超时时间需在 1 到 600 秒之间'
  }
  if (form.provider === 'local') {
    if (!form.model.trim()) return '本地模型必须填写模型名称'
  } else {
    const endpoint = form.endpoint.trim()
    if (!endpoint) return '请填写接口地址'
    try {
      const url = new URL(endpoint)
      if (url.protocol !== 'http:' && url.protocol !== 'https:') {
        return '接口地址需以 http:// 或 https:// 开头'
      }
    } catch {
      return '接口地址需以 http:// 或 https:// 开头'
    }
  }
  if (form.provider === 'cloud') {
    const hasSavedKey =
      Boolean(editingId.value && editingEngine.value?.hasKey) && !form.clearApiKey
    if (!form.apiKey.trim() && !hasSavedKey) {
      return '云端 API 引擎需填写百度智能云 API Key（千帆 bce-v3/... 或 API Key:Secret Key）'
    }
  }
  if (!form.enabled && editingEngine.value?.enabled && enabledEngines.value.length <= 1) {
    return '至少需要保留一个启用的识别引擎'
  }
  return null
}

async function handleSubmit(): Promise<void> {
  if (actionBusy.value) return
  const error = validateForm()
  if (error) {
    ElMessage.warning(error)
    return
  }
  actionBusy.value = true
  const name = form.name.trim()
  try {
    if (editingId.value) {
      const id = editingId.value
      const wasActive = activeEngineId.value === id
      const updated = await updateEngine(id, { ...form })
      if (wasActive && updated && !updated.enabled) {
        ElMessage.success(
          `已停用「${name}」，当前引擎已切换为「${activeEngine.value?.name ?? '其他引擎'}」`,
        )
      } else {
        ElMessage.success(`已保存「${name}」的引擎配置`)
      }
      resetForm()
      return
    }
    const added = await addEngine({ ...form })
    if (added?.enabled && activeEngineId.value === added.id) {
      ElMessage.success(`已新增引擎「${added.name}」并设为当前引擎`)
    } else if (added) {
      ElMessage.success(`已新增引擎「${added.name}」（未启用）`)
    } else {
      ElMessage.success(`已新增引擎「${name}」`)
    }
    resetForm()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    actionBusy.value = false
  }
}

async function handleSetActive(engine: OcrEngineConfig): Promise<void> {
  if (actionBusy.value) return
  if (!engine.enabled) {
    ElMessage.warning('请先启用该引擎')
    return
  }
  actionBusy.value = true
  try {
    await setActiveEngine(engine.id)
    ElMessage.success(`当前识别引擎已切换为「${engine.name}」`)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    actionBusy.value = false
  }
}

async function toggleEngineEnabled(engine: OcrEngineConfig): Promise<void> {
  if (actionBusy.value) return
  const nextEnabled = !engine.enabled
  if (!nextEnabled && enabledEngines.value.length <= 1) {
    ElMessage.warning('至少需要保留一个启用的识别引擎')
    return
  }
  actionBusy.value = true
  const wasActive = activeEngineId.value === engine.id
  try {
    await updateEngine(engine.id, { ...toInput(engine), enabled: nextEnabled })
    if (editingId.value === engine.id) form.enabled = nextEnabled
    if (!nextEnabled && wasActive) {
      ElMessage.success(
        `已停用「${engine.name}」，当前引擎已切换为「${activeEngine.value?.name ?? '其他引擎'}」`,
      )
    } else {
      ElMessage.success(nextEnabled ? `已启用「${engine.name}」` : `已停用「${engine.name}」`)
    }
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    actionBusy.value = false
  }
}

async function handleDelete(engine: OcrEngineConfig): Promise<void> {
  if (engine.builtin || actionBusy.value) return
  try {
    await ElMessageBox.confirm(
      `确定删除自定义引擎「${engine.name}」吗？删除后将无法再用于识别。`,
      '删除识别引擎',
      {
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  actionBusy.value = true
  const wasActive = activeEngineId.value === engine.id
  try {
    await removeEngine(engine.id)
    if (editingId.value === engine.id) resetForm()
    ElMessage.success(
      wasActive
        ? `已删除引擎「${engine.name}」，当前引擎切换为「${activeEngine.value?.name ?? '其他引擎'}」`
        : `已删除引擎「${engine.name}」`,
    )
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    actionBusy.value = false
  }
}

async function handleResetDefaults(): Promise<void> {
  if (actionBusy.value) return
  try {
    await ElMessageBox.confirm(
      '确定恢复默认引擎列表吗？自定义引擎与已修改的配置将被移除，当前引擎恢复为 RapidOCR PP-OCRv6 轻量 CPU。',
      '恢复默认引擎',
      {
        confirmButtonText: '恢复默认',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  actionBusy.value = true
  try {
    await resetEngines()
    resetForm()
    ElMessage.success('已恢复默认识别引擎')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    actionBusy.value = false
  }
}

async function retryLoad(): Promise<void> {
  try {
    await loadEngines()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

function goWorkbench(): void {
  activePage.value = 'workbench'
}
</script>

<template>
  <div class="engine-view">
    <div class="engine-header">
      <div>
        <h1 class="page-title">引擎设置</h1>
        <p class="page-sub">
          识别引擎可自定义：新增本地模型、云端 API 或自定义 HTTP 接口，设为当前后在工作台直接使用
        </p>
      </div>
      <div class="header-actions">
        <el-button @click="goWorkbench">返回工作台识别</el-button>
        <el-button :disabled="actionBusy" @click="startCreate('custom')">新增自定义引擎</el-button>
        <el-button :disabled="actionBusy" @click="handleResetDefaults">恢复默认引擎</el-button>
      </div>
    </div>

    <div class="engine-scroll">
      <div v-if="enginesError" class="backend-alert" role="alert">
        <div class="backend-alert-text">
          <strong>{{ enginesLoaded ? '刷新引擎配置失败：' : '无法连接后端引擎接口：' }}</strong>
          {{ enginesError }}
        </div>
        <el-button size="small" :loading="enginesLoading" @click="retryLoad">重试连接</el-button>
      </div>

      <div v-if="enginesLoading && !enginesLoaded" class="engine-loading-panel">
        <span class="loading-spinner" aria-hidden="true"></span>
        <div>
          <div class="loading-title">正在从后端加载引擎配置…</div>
          <div class="loading-hint">读取 /api/engines 中的引擎列表、当前引擎与状态</div>
        </div>
      </div>

      <template v-else>
      <div class="engine-summary">
        <div class="summary-card blue">
          <div class="summary-label">当前识别引擎</div>
          <div class="summary-value">{{ activeEngineDisplayName }}</div>
          <div class="summary-hint">
            {{
              activeEngine
                ? `${ENGINE_PROVIDER_LABELS[activeEngine.provider]} · 模型：${activeEngine.model || '未填写'}`
                : '请在确认后端连接后重试或新增识别引擎'
            }}
          </div>
        </div>
        <div class="summary-card" :class="activeStatus.ready ? 'green' : 'amber'">
          <div class="summary-label">当前引擎状态</div>
          <div class="summary-value">{{ activeStatus.text }}</div>
          <div class="summary-hint">{{ activeStatus.hint }}</div>
        </div>
        <div class="summary-card indigo">
          <div class="summary-label">已启用引擎</div>
          <div class="summary-value">
            {{ enabledEngines.length }} <span>/ {{ engines.length }} 个</span>
          </div>
          <div class="summary-hint">内置引擎可编辑不可删除，自定义引擎可自由增删与启停</div>
        </div>
      </div>

      <div class="engine-layout">
        <section class="panel engine-list-panel">
          <div class="panel-head">
            <div>
              <div class="panel-title">识别引擎列表</div>
              <div class="panel-sub">
                工作台“识别引擎”下拉直接读取此列表；点击“设为当前”可切换默认使用的引擎
              </div>
            </div>
            <span class="panel-count">
              共 {{ engines.length }} 个 · 已启用 {{ enabledEngines.length }} 个
            </span>
          </div>

          <div class="engine-list">
            <div v-if="!engines.length" class="engine-empty">
              暂未获取到识别引擎，请确认后端服务已启动后点击“重试连接”，或点击右上角“恢复默认引擎”。
            </div>
            <article
              v-for="engine in engines"
              :key="engine.id"
              class="engine-card"
              :class="{
                active: engine.id === activeEngineId,
                editing: engine.id === editingId,
                disabled: !engine.enabled,
              }"
            >
              <div class="engine-card-head">
                <div class="engine-title-wrap">
                  <div class="engine-name-row">
                    <span class="engine-name">{{ engine.name }}</span>
                    <span v-if="engine.id === activeEngineId" class="tag current">当前使用</span>
                    <span v-if="engine.builtin" class="tag builtin">内置</span>
                    <span class="tag" :class="engine.enabled ? 'enabled' : 'disabled'">
                      {{ engine.enabled ? '已启用' : '已停用' }}
                    </span>
                  </div>
                  <div class="engine-badges">
                    <span class="provider-badge">{{ ENGINE_PROVIDER_LABELS[engine.provider] }}</span>
                    <span class="status-badge" :class="engineStatusOf(engine).tone">
                      {{ engineStatusOf(engine).text }}
                    </span>
                  </div>
                </div>
                <div class="engine-card-actions">
                  <el-button
                    v-if="engine.id !== activeEngineId"
                    size="small"
                    :disabled="actionBusy || !engine.enabled"
                    @click="handleSetActive(engine)"
                  >
                    设为当前
                  </el-button>
                  <el-button size="small" :disabled="actionBusy" @click="startEdit(engine)">
                    编辑
                  </el-button>
                  <el-button size="small" :disabled="actionBusy" @click="toggleEngineEnabled(engine)">
                    {{ engine.enabled ? '停用' : '启用' }}
                  </el-button>
                  <el-button
                    v-if="!engine.builtin"
                    size="small"
                    type="danger"
                    plain
                    :disabled="actionBusy"
                    @click="handleDelete(engine)"
                  >
                    删除
                  </el-button>
                </div>
              </div>

              <div class="engine-meta-grid">
                <div class="meta-item">
                  <span class="meta-label">接口地址</span>
                  <span class="meta-value" :title="engine.endpoint || '未填写'">
                    {{ engine.endpoint || '未填写' }}
                  </span>
                </div>
                <div class="meta-item">
                  <span class="meta-label">模型</span>
                  <span class="meta-value">{{ engine.model || '未填写' }}</span>
                </div>
                <div class="meta-item">
                  <span class="meta-label">API Key</span>
                  <span class="meta-value">
                    {{ engine.hasKey ? '已保存（不回传明文）' : '未填写' }}
                  </span>
                </div>
                <div class="meta-item">
                  <span class="meta-label">超时</span>
                  <span class="meta-value">{{ engine.timeoutSec }} 秒</span>
                </div>
              </div>

              <div class="engine-note" :class="{ subtle: !engine.note }">
                {{ engine.note || engineStatusOf(engine).hint }}
              </div>

              <div
                v-if="isInstallPanelVisible(engine)"
                class="model-install-panel"
                :class="{ error: isModelFailed(engine), installing: isModelInstalling(engine) }"
              >
                <template v-if="isModelInstalling(engine)">
                  <div class="model-install-head">
                    <span class="model-install-title">正在安装本地模型</span>
                    <span class="model-install-percent">{{ modelOf(engine)?.progress ?? 0 }}%</span>
                  </div>
                  <el-progress
                    :percentage="modelOf(engine)?.progress ?? 0"
                    :stroke-width="6"
                    :show-text="false"
                  />
                  <div class="model-install-detail">
                    {{ modelOf(engine)?.phase || '正在安装' }}
                    <template v-if="modelOf(engine)?.message">
                      · {{ modelOf(engine)?.message }}
                    </template>
                  </div>
                </template>
                <template v-else>
                  <div class="model-install-head">
                    <span class="model-install-title">
                      {{ isModelFailed(engine) ? '本地模型安装失败' : '未检测到本地模型' }}
                    </span>
                    <el-button
                      size="small"
                      :type="isModelFailed(engine) ? 'danger' : 'primary'"
                      :plain="isModelFailed(engine)"
                      :loading="installSubmittingId === engine.id"
                      :disabled="modelInstallDisabled(engine)"
                      @click="handleInstallModel(engine)"
                    >
                      {{ isModelFailed(engine) ? '重试安装' : '一键安装' }}
                    </el-button>
                  </div>
                  <div v-if="isModelFailed(engine)" class="model-install-error">
                    {{ modelOf(engine)?.error || '安装未完成，请检查网络或缓存后重试' }}
                  </div>
                  <div v-else class="model-install-detail">
                    <template v-if="modelOf(engine)?.bundled">
                      缺少 RapidOCR 运行依赖或内置 ONNX 模型，点击“一键安装”自动安装（约
                      {{ formatModelSize(modelOf(engine)?.requiredBytes ?? 0) }}，优先使用国内 PyPI
                      镜像，模型随依赖内置）
                    </template>
                    <template v-else>
                      缺少该引擎所需模型文件，点击“一键安装”自动安装（约
                      {{ formatModelSize(modelOf(engine)?.requiredBytes ?? 0) }}，优先复用本机缓存，无缓存时从
                      ModelScope 国内源下载）
                    </template>
                  </div>
                </template>
              </div>
            </article>
          </div>
        </section>

        <section class="panel engine-form-panel">
          <div class="panel-head">
            <div>
              <div class="panel-title">{{ formTitle }}</div>
              <div class="panel-sub">
                {{
                  isEditing
                    ? '修改后保存，工作台与顶栏状态会立即同步'
                    : '填写引擎信息后保存；启用时自动设为当前引擎'
                }}
              </div>
            </div>
            <span v-if="isEditing" class="panel-count editing-count">编辑中</span>
          </div>

          <form class="engine-form" novalidate @submit.prevent="handleSubmit">
            <div class="form-field">
              <span class="form-label">引擎名称 <em>*</em></span>
              <el-input
                v-model="form.name"
                maxlength="30"
                show-word-limit
                placeholder="例如：百度 OCR 生产环境 / 本机 PP-OCRv5"
              />
            </div>

            <div class="form-field">
              <span class="form-label">引擎类型 <em>*</em></span>
              <el-select v-model="form.provider" class="full-width">
                <el-option
                  v-for="option in providerOptions"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
              <span class="form-hint">{{ providerHint }}</span>
            </div>

            <div class="form-field">
              <span class="form-label">
                接口地址
                <em v-if="endpointRequired">*</em>
                <span v-else class="optional">可选</span>
              </span>
              <el-input v-model="form.endpoint" clearable :placeholder="endpointPlaceholder" />
              <span class="form-hint">{{ endpointHint }}</span>
            </div>

            <div class="form-row">
              <div class="form-field">
                <span class="form-label">
                  模型名称
                  <em v-if="form.provider === 'local'">*</em>
                  <span v-else class="optional">可选</span>
                </span>
                <el-input v-model="form.model" :placeholder="modelPlaceholder" />
              </div>
              <div class="form-field">
                <span class="form-label">超时时间（秒）</span>
                <el-input-number
                  v-model="form.timeoutSec"
                  class="full-width"
                  :min="1"
                  :max="600"
                  :step="10"
                  controls-position="right"
                />
              </div>
            </div>

            <div class="form-field">
              <span class="form-label">
                API Key / Token
                <em
                  v-if="
                    form.provider === 'cloud' &&
                    !(isEditing && editingEngine?.hasKey && !form.clearApiKey)
                  "
                >
                  *
                </em>
                <span v-else class="optional">可选</span>
              </span>
              <el-input
                v-model="form.apiKey"
                type="password"
                show-password
                autocomplete="new-password"
                :placeholder="keyPlaceholder"
              />
              <span class="form-hint">{{ keyHint }}</span>
              <label
                v-if="isEditing && editingEngine?.hasKey"
                class="form-check clear-key-check"
              >
                <input
                  v-model="form.clearApiKey"
                  type="checkbox"
                  :disabled="actionBusy || form.apiKey.trim().length > 0"
                />
                <span>清除服务端已保存的 API Key（输入新密钥时不可勾选）</span>
              </label>
            </div>

            <div class="form-field">
              <span class="form-label">
                备注
                <span class="optional">可选</span>
              </span>
              <el-input
                v-model="form.note"
                type="textarea"
                :rows="2"
                maxlength="120"
                show-word-limit
                placeholder="例如：用于手写票据补充识别，夜间低峰调用"
              />
            </div>

            <label class="form-check">
              <input v-model="form.enabled" type="checkbox" />
              <span>启用该引擎（启用后可在工作台“识别引擎”下拉中选择）</span>
            </label>

            <div class="form-actions">
              <el-button
                type="primary"
                native-type="submit"
                :loading="actionBusy"
                :disabled="actionBusy"
              >
                {{ isEditing ? '保存修改' : '保存并添加引擎' }}
              </el-button>
              <el-button v-if="isEditing" :disabled="actionBusy" @click="resetForm">
                取消编辑
              </el-button>
              <el-button v-else :disabled="actionBusy" @click="startCreate('custom')">
                重置表单
              </el-button>
            </div>

            <div v-if="editingEngine" class="editing-tip">
              正在编辑「{{ editingEngine.name }}」，保存后立即生效；如需新增其他引擎请先取消编辑。{{
                editingEngine.hasKey ? '已保存的 API Key 不回填，留空即保持原密钥。' : ''
              }}
            </div>
          </form>
        </section>
      </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.engine-view {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 22px 0;
}

.engine-header {
  flex-shrink: 0;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px 20px;
  flex-wrap: wrap;
}

.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.2px;
}

.page-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--ink-3);
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.engine-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 18px;
}

.backend-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border: 1px solid #f1c4c4;
  border-radius: 10px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
  line-height: 1.6;
}

.backend-alert-text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}

.engine-loading-panel {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 24px 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #ffffff;
  box-shadow: var(--shadow);
}

.loading-spinner {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  border: 2px solid #dbe4f5;
  border-top-color: var(--blue);
  border-radius: 50%;
  animation: engine-spin 0.8s linear infinite;
}

@keyframes engine-spin {
  to {
    transform: rotate(360deg);
  }
}

.loading-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.loading-hint {
  margin-top: 3px;
  font-size: 12px;
  color: var(--ink-3);
}

.engine-empty {
  padding: 24px 14px;
  border: 1px dashed var(--line);
  border-radius: 10px;
  color: var(--ink-3);
  font-size: 12px;
  line-height: 1.7;
  text-align: center;
}

.engine-summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.summary-card {
  position: relative;
  overflow: hidden;
  padding: 14px 18px 13px 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #ffffff;
  box-shadow: var(--shadow);
}

.summary-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: var(--accent);
}

.summary-card.blue {
  --accent: #2f6bff;
}

.summary-card.indigo {
  --accent: #5a5fd6;
}

.summary-card.amber {
  --accent: #e09a2b;
}

.summary-card.green {
  --accent: #169c63;
}

.summary-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
}

.summary-value {
  margin-top: 6px;
  font-size: 20px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.2px;
  line-height: 1.3;
  word-break: break-word;
}

.summary-value span {
  font-size: 12px;
  font-weight: 500;
  color: var(--ink-3);
}

.summary-hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.5;
}

.engine-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(340px, 0.85fr);
  gap: 14px;
  align-items: start;
}

.panel {
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 15px 18px 16px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.panel-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.panel-sub {
  margin-top: 3px;
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.5;
}

.panel-count {
  flex-shrink: 0;
  padding: 4px 10px;
  border-radius: 999px;
  background: #f2f5fa;
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
}

.editing-count {
  background: var(--warn-soft);
  color: var(--warn);
}

.engine-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #ffffff;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.engine-card + .engine-card {
  margin-top: 10px;
}

.engine-card.active {
  border-color: #a8c2ff;
  background: #fbfdff;
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.08);
}

.engine-card.editing {
  border-color: #e3b56d;
  box-shadow: 0 0 0 2px rgba(201, 122, 18, 0.08);
}

.engine-card.disabled {
  opacity: 0.78;
}

.engine-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px 10px;
  flex-wrap: wrap;
}

.engine-title-wrap {
  flex: 1 1 220px;
  min-width: 0;
}

.engine-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.engine-name {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
  word-break: break-all;
}

.tag {
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}

.tag.current {
  background: var(--blue-soft);
  color: var(--blue);
}

.tag.builtin {
  background: #eff2f7;
  color: var(--ink-2);
}

.tag.enabled {
  background: var(--ok-soft);
  color: var(--ok);
}

.tag.disabled {
  background: #eef2f8;
  color: var(--ink-3);
}

.engine-badges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 6px;
}

.provider-badge {
  padding: 1px 7px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #fafbfd;
  color: var(--ink-2);
  font-size: 11px;
  line-height: 1.6;
}

.status-badge {
  padding: 1px 7px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
}

.status-badge.ready {
  background: var(--ok-soft);
  color: var(--ok);
}

.status-badge.idle {
  background: #eef2f8;
  color: var(--ink-2);
}

.status-badge.warn {
  background: var(--warn-soft);
  color: var(--warn);
}

.engine-card-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.engine-card-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.engine-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px 14px;
  padding: 8px 10px;
  border: 1px solid var(--line-soft);
  border-radius: 8px;
  background: #f8faff;
}

.meta-item {
  display: flex;
  gap: 6px;
  min-width: 0;
  font-size: 12px;
  line-height: 1.5;
}

.meta-label {
  flex-shrink: 0;
  color: var(--ink-3);
}

.meta-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ink-2);
}

.engine-note {
  font-size: 12px;
  color: var(--ink-2);
  line-height: 1.6;
  word-break: break-word;
}

.engine-note.subtle {
  color: var(--ink-3);
}

.model-install-panel {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 9px 11px;
  border: 1px solid #dbe4f5;
  border-radius: 8px;
  background: #f6f9ff;
}

.model-install-panel.installing {
  border-color: #bcd0ff;
  background: #f3f7ff;
}

.model-install-panel.error {
  border-color: #f1c4c4;
  background: var(--danger-soft);
}

.model-install-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.model-install-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
}

.model-install-percent {
  font-size: 12px;
  font-weight: 600;
  color: var(--blue);
}

.model-install-detail {
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.6;
  word-break: break-word;
}

.model-install-error {
  font-size: 11px;
  color: var(--danger);
  line-height: 1.6;
  word-break: break-word;
}

.model-install-panel :deep(.el-progress-bar__outer) {
  background-color: #dbe6ff;
}

.engine-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.form-label {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
}

.form-label em {
  color: var(--danger);
  font-style: normal;
}

.form-label .optional {
  font-size: 11px;
  font-weight: 400;
  color: var(--ink-3);
}

.form-hint {
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.5;
}

.form-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 10px;
}

.full-width {
  width: 100%;
}

.form-check {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  font-size: 12px;
  color: var(--ink-2);
  line-height: 1.5;
  cursor: pointer;
}

.form-check input {
  margin-top: 2px;
  width: 14px;
  height: 14px;
  accent-color: var(--blue);
  flex-shrink: 0;
}

.form-check input:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.clear-key-check {
  margin-top: 2px;
  color: var(--warn);
}

.form-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.form-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.editing-tip {
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--warn-soft);
  color: var(--warn);
  font-size: 11px;
  line-height: 1.6;
}

@media (max-width: 1180px) {
  .engine-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 900px) {
  .engine-view {
    padding: 12px 12px 0;
  }

  .engine-summary {
    grid-template-columns: minmax(0, 1fr);
  }

  .engine-meta-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 560px) {
  .form-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
