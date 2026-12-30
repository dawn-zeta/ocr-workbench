<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { OcrEngineConfig, PendingImage } from '@/types/ledger'

const props = defineProps<{
  pending: PendingImage[]
  engines: OcrEngineConfig[]
  activeEngineId: string
  recognizing: boolean
  cancelling: boolean
  progressDone: number
  progressTotal: number
}>()

const emit = defineEmits<{
  (e: 'change-engine', id: string): void
  (e: 'manage-engines'): void
  (e: 'add-files', files: File[]): void
  (e: 'remove-pending', id: string): void
  (e: 'clear-pending'): void
  (e: 'start-recognize'): void
  (e: 'cancel-recognize'): void
  (e: 'retry-pending', id: string): void
}>()

const fileInputRef = ref<HTMLInputElement | null>(null)
const videoRef = ref<HTMLVideoElement | null>(null)
const cameraOn = ref(false)
const cameraBusy = ref(false)
const cameraError = ref('')
const devices = ref<MediaDeviceInfo[]>([])
const selectedDeviceId = ref('default')
const dragActive = ref(false)
let dragDepth = 0
let stream: MediaStream | null = null

const engineProxy = computed<string>({
  get: () => props.activeEngineId,
  set: (value) => emit('change-engine', value),
})

const progressPercent = computed(() => {
  if (!props.progressTotal) return 0
  return Math.min(100, Math.round((props.progressDone / props.progressTotal) * 100))
})

const progressStatus = computed<'success' | 'exception' | undefined>(() => {
  if (props.recognizing || !props.progressTotal) return undefined
  if (props.progressDone !== props.progressTotal) return undefined
  return props.pending.some((item) => item.status === 'failed') ? 'exception' : 'success'
})

const progressCaption = computed(() => {
  if (props.recognizing) return props.cancelling ? '正在中断识别并终止当前任务…' : '正在逐张识别并整理表格…'
  const failedCount = props.pending.filter((item) => item.status === 'failed').length
  const cancelledCount = props.pending.filter((item) => item.status === 'cancelled').length
  if (cancelledCount > 0 && failedCount > 0) {
    return `已中断识别，${cancelledCount} 张保留在待识别列表，另有 ${failedCount} 张失败`
  }
  if (cancelledCount > 0) return `已中断识别，${cancelledCount} 张图片保留在待识别列表`
  if (failedCount > 0) return `有 ${failedCount} 张图片识别失败，可点击重试`
  if (props.progressTotal > 0 && props.progressDone === props.progressTotal) {
    return '本轮识别已完成，结果已合并到总台账'
  }
  if (props.pending.length > 0) return `有 ${props.pending.length} 张图片等待识别`
  return '等待添加图片'
})

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function formatTimestamp(): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(
    now.getMinutes(),
  )}${pad(now.getSeconds())}`
}

function triggerUpload(): void {
  if (props.recognizing) return
  fileInputRef.value?.click()
}

function addFiles(files: File[]): void {
  if (props.recognizing) {
    ElMessage.info('识别进行中，请等待本轮完成后再添加图片')
    return
  }
  const images = files.filter((file) => file.type.startsWith('image/'))
  if (!images.length) {
    if (files.length) ElMessage.warning('请选择图片文件（PNG / JPG / WebP 等）')
    return
  }
  emit('add-files', images)
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  addFiles(Array.from(input.files ?? []))
  input.value = ''
}

function onDragEnter(event: DragEvent): void {
  event.preventDefault()
  dragDepth += 1
  dragActive.value = true
}

function onDragOver(event: DragEvent): void {
  event.preventDefault()
}

function onDragLeave(): void {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragActive.value = false
}

function onDrop(event: DragEvent): void {
  event.preventDefault()
  dragDepth = 0
  dragActive.value = false
  const files = Array.from(event.dataTransfer?.files ?? [])
  if (files.length) addFiles(files)
}

function handlePaste(event: ClipboardEvent): void {
  const items = event.clipboardData?.items
  if (!items) return
  const files: File[] = []
  for (const item of Array.from(items)) {
    if (item.kind === 'file' && item.type.startsWith('image/')) {
      const file = item.getAsFile()
      if (file) files.push(file)
    }
  }
  if (files.length) {
    event.preventDefault()
    addFiles(files)
  }
}

function stopStream(): void {
  if (stream) {
    stream.getTracks().forEach((track) => track.stop())
    stream = null
  }
  if (videoRef.value) {
    videoRef.value.srcObject = null
  }
}

function describeCameraError(error: unknown): string {
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError' || error.name === 'SecurityError') {
      return '摄像头权限被拒绝，请在浏览器地址栏允许访问后重试'
    }
    if (error.name === 'NotFoundError') {
      return '未检测到可用的摄像头设备'
    }
    if (error.name === 'NotReadableError') {
      return '摄像头正被其他程序占用，请关闭占用后重试'
    }
    if (error.name === 'OverconstrainedError') {
      return '所选摄像头当前不可用，请切换其他设备'
    }
  }
  return '无法打开摄像头，请检查设备连接与浏览器权限'
}

async function openCamera(deviceId: string): Promise<void> {
  if (!navigator.mediaDevices?.getUserMedia) {
    cameraError.value = '当前浏览器环境不支持摄像头调用'
    return
  }
  cameraBusy.value = true
  cameraError.value = ''
  stopStream()
  cameraOn.value = false
  try {
    const constraints: MediaStreamConstraints = {
      audio: false,
      video: deviceId && deviceId !== 'default' ? { deviceId: { exact: deviceId } } : true,
    }
    const mediaStream = await navigator.mediaDevices.getUserMedia(constraints)
    stream = mediaStream
    cameraOn.value = true
    await nextTick()
    if (videoRef.value) {
      videoRef.value.srcObject = mediaStream
      void videoRef.value.play().catch(() => undefined)
    }
    const allDevices = await navigator.mediaDevices.enumerateDevices()
    devices.value = allDevices.filter((device) => device.kind === 'videoinput')
    const track = mediaStream.getVideoTracks()[0]
    const activeId = track?.getSettings().deviceId
    if (activeId) selectedDeviceId.value = activeId
  } catch (error) {
    cameraOn.value = false
    stopStream()
    cameraError.value = describeCameraError(error)
    ElMessage.warning(cameraError.value)
  } finally {
    cameraBusy.value = false
  }
}

function closeCamera(): void {
  stopStream()
  cameraOn.value = false
  cameraError.value = ''
}

function toggleCamera(): void {
  if (props.recognizing) return
  if (cameraOn.value) closeCamera()
  else void openCamera(selectedDeviceId.value)
}

function onDeviceChange(): void {
  if (cameraOn.value && !props.recognizing) {
    void openCamera(selectedDeviceId.value)
  }
}

function deviceLabel(device: MediaDeviceInfo, index: number): string {
  const label = device.label?.trim()
  return label ? `摄像头 ${index + 1} · ${label}` : `摄像头 ${index + 1}`
}

function capture(): void {
  const video = videoRef.value
  if (!cameraOn.value || !video || !video.videoWidth) {
    ElMessage.warning('请先打开摄像头并等待画面就绪')
    return
  }
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  const context = canvas.getContext('2d')
  if (!context) {
    ElMessage.error('无法创建拍照画布')
    return
  }
  context.drawImage(video, 0, 0, canvas.width, canvas.height)
  canvas.toBlob((blob) => {
    if (!blob) {
      ElMessage.error('拍照失败，请重试')
      return
    }
    const file = new File([blob], `拍照_${formatTimestamp()}.png`, { type: blob.type || 'image/png' })
    emit('add-files', [file])
  }, 'image/png')
}

onMounted(() => {
  window.addEventListener('paste', handlePaste)
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', handlePaste)
  stopStream()
})
</script>

<template>
  <section
    class="operation-bar"
    @dragenter="onDragEnter"
    @dragover="onDragOver"
    @dragleave="onDragLeave"
    @drop="onDrop"
  >
    <div class="op-row op-controls">
      <div class="op-group">
        <span class="op-label">摄像头</span>
        <el-button
          :type="cameraOn ? 'danger' : ''"
          :plain="cameraOn"
          :loading="cameraBusy"
          :disabled="recognizing"
          @click="toggleCamera"
        >
          {{ cameraOn ? '关闭摄像头' : '打开摄像头' }}
        </el-button>
        <el-select
          v-model="selectedDeviceId"
          class="device-select"
          placeholder="默认摄像头"
          :disabled="recognizing || cameraBusy"
          @change="onDeviceChange"
        >
          <el-option label="默认摄像头" value="default" />
          <el-option
            v-for="(device, index) in devices"
            :key="device.deviceId || index"
            :label="deviceLabel(device, index)"
            :value="device.deviceId"
          />
        </el-select>
        <el-button :disabled="!cameraOn || recognizing" @click="capture">拍照加入列表</el-button>
      </div>

      <div class="op-sep"></div>

      <div class="op-group">
        <el-button :disabled="recognizing" @click="triggerUpload">上传图片</el-button>
        <input
          ref="fileInputRef"
          class="file-input"
          type="file"
          accept="image/*"
          multiple
          @change="onFileChange"
        />
        <span class="op-hint">支持拖拽 / Ctrl+V 粘贴图片</span>
      </div>

      <div class="op-sep"></div>

      <div class="op-group">
        <span class="op-label">识别引擎</span>
        <el-select
          v-model="engineProxy"
          class="engine-select"
          placeholder="选择识别引擎"
          :disabled="recognizing"
        >
          <el-option
            v-for="item in engines"
            :key="item.id"
            :label="item.enabled ? item.name : `${item.name}（已停用）`"
            :value="item.id"
            :disabled="!item.enabled"
          />
        </el-select>
        <el-button :disabled="recognizing" @click="emit('manage-engines')">引擎设置</el-button>
      </div>

      <div class="op-actions">
        <span class="pending-count">待识别 {{ pending.length }} 张</span>
        <el-button
          type="primary"
          :loading="recognizing"
          :disabled="!pending.length || recognizing"
          @click="emit('start-recognize')"
        >
          {{ recognizing ? '识别中…' : '开始识别' }}
        </el-button>
        <el-button
          v-if="recognizing"
          type="danger"
          plain
          :loading="cancelling"
          :disabled="cancelling"
          @click="emit('cancel-recognize')"
        >
          {{ cancelling ? '中断中…' : '中断识别' }}
        </el-button>
        <el-button
          :disabled="!pending.length || recognizing"
          @click="emit('clear-pending')"
        >
          清空待识别
        </el-button>
      </div>
    </div>

    <div v-if="cameraOn || cameraError" class="camera-strip">
      <div v-if="cameraOn" class="camera-preview">
        <video ref="videoRef" autoplay muted playsinline></video>
        <span class="camera-tag">实时预览</span>
      </div>
      <div v-if="cameraError" class="camera-error">{{ cameraError }}</div>
    </div>

    <div class="op-row op-queue">
      <div class="queue-list" :class="{ empty: pending.length === 0 }">
        <template v-if="pending.length">
          <div
            v-for="item in pending"
            :key="item.id"
            class="queue-item"
            :class="{
              running: item.status === 'running',
              done: item.status === 'done',
              failed: item.status === 'failed',
              cancelled: item.status === 'cancelled',
            }"
            :title="item.error || item.name"
          >
            <div class="queue-thumb">
              <img :src="item.url" :alt="item.name" />
              <span v-if="item.status === 'running'" class="queue-state">识别中</span>
              <span v-else-if="item.status === 'done'" class="queue-state done">完成</span>
              <span v-else-if="item.status === 'failed'" class="queue-state failed">失败</span>
              <span v-else-if="item.status === 'cancelled'" class="queue-state cancelled">已中断</span>
            </div>
            <div class="queue-meta">
              <span class="queue-name" :title="item.name">{{ item.name }}</span>
              <span
                v-if="item.status === 'failed' && item.error"
                class="queue-error"
                :title="item.error"
              >
                {{ item.error }}
              </span>
              <span v-else class="queue-size">{{ formatSize(item.size) }}</span>
              <button
                v-if="item.status === 'failed' && !recognizing"
                class="queue-retry"
                type="button"
                @click="emit('retry-pending', item.id)"
              >
                重试
              </button>
            </div>
            <button
              v-if="!recognizing"
              class="queue-remove"
              type="button"
              title="移除这张图片"
              @click="emit('remove-pending', item.id)"
            >
              ×
            </button>
          </div>
        </template>
        <div v-else class="queue-empty" @click="triggerUpload">
          <span class="queue-empty-strong">点击上传图片</span>
          <span>或把票据图片拖拽 / 粘贴到这里</span>
        </div>
      </div>

      <div class="progress-panel">
        <div class="progress-head">
          <span>识别进度</span>
          <span class="progress-num">{{ progressDone }} / {{ progressTotal }}</span>
        </div>
        <el-progress
          :percentage="progressPercent"
          :show-text="false"
          :stroke-width="7"
          :status="progressStatus"
        />
        <div class="progress-caption">{{ progressCaption }}</div>
      </div>
    </div>

    <div v-if="dragActive" class="drop-mask">松开鼠标，将图片加入待识别列表</div>
  </section>
</template>

<style scoped>
.operation-bar {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  flex-shrink: 0;
}

.op-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.op-controls {
  gap: 10px 12px;
}

.op-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
}

.op-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
  white-space: nowrap;
}

.op-hint {
  font-size: 12px;
  color: var(--ink-3);
  white-space: nowrap;
}

.op-sep {
  width: 1px;
  height: 22px;
  background: var(--line);
  flex-shrink: 0;
}

.device-select {
  width: 176px;
}

.engine-select {
  width: 178px;
}

.file-input {
  display: none;
}

.op-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}

.pending-count {
  font-size: 12px;
  color: var(--ink-2);
  background: #f3f6fb;
  padding: 5px 10px;
  border-radius: 999px;
  white-space: nowrap;
}

.camera-strip {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.camera-preview {
  position: relative;
  width: 212px;
  height: 119px;
  border-radius: 10px;
  overflow: hidden;
  background: #0e1728;
  border: 1px solid var(--line);
  flex-shrink: 0;
}

.camera-preview video {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.camera-tag {
  position: absolute;
  left: 8px;
  top: 8px;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(15, 28, 52, 0.65);
  color: #fff;
  font-size: 11px;
}

.camera-error {
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
  line-height: 1.6;
}

.op-queue {
  align-items: stretch;
  gap: 14px;
  flex-wrap: nowrap;
}

.queue-list {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: stretch;
  gap: 10px;
  overflow-x: auto;
  padding: 1px;
}

.queue-list.empty {
  padding: 0;
}

.queue-empty {
  flex: 1;
  min-height: 54px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex-wrap: wrap;
  border: 1px dashed #cbd7e8;
  border-radius: 10px;
  background: #fafbfe;
  color: var(--ink-3);
  font-size: 12px;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.queue-empty:hover {
  border-color: var(--blue);
  background: var(--blue-soft);
}

.queue-empty-strong {
  color: var(--blue);
  font-weight: 600;
}

.queue-item {
  position: relative;
  flex-shrink: 0;
  width: 182px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fafbfd;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.queue-item.running {
  border-color: #9bb9ff;
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.1);
}

.queue-item.done {
  border-color: #b7e6cf;
  background: #f6fcf9;
}

.queue-item.failed {
  border-color: #f0b6b6;
  background: #fff8f8;
}

.queue-item.cancelled {
  border-color: #e3c9a4;
  background: #fffaf2;
}

.queue-thumb {
  position: relative;
  width: 58px;
  height: 42px;
  border-radius: 6px;
  overflow: hidden;
  background: #e9eef6;
  flex-shrink: 0;
}

.queue-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.queue-state {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 1px 0;
  background: rgba(15, 28, 52, 0.72);
  color: #fff;
  font-size: 10px;
  text-align: center;
}

.queue-state.done {
  background: rgba(22, 156, 99, 0.86);
}

.queue-state.failed {
  background: rgba(211, 67, 67, 0.88);
}

.queue-state.cancelled {
  background: rgba(176, 115, 34, 0.9);
}

.queue-meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.queue-name {
  font-size: 12px;
  font-weight: 500;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.queue-size {
  font-size: 11px;
  color: var(--ink-3);
}

.queue-error {
  display: block;
  max-width: 100%;
  font-size: 11px;
  color: var(--danger);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.queue-retry {
  align-self: flex-start;
  padding: 1px 8px;
  border: 1px solid #f0b6b6;
  border-radius: 999px;
  background: #fff;
  color: var(--danger);
  font-size: 11px;
  line-height: 18px;
}

.queue-retry:hover {
  background: var(--danger-soft);
}

.queue-remove {
  position: absolute;
  top: 2px;
  right: 3px;
  width: 17px;
  height: 17px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: #fff;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.queue-remove:hover {
  color: var(--danger);
  border-color: #f0b6b6;
}

.progress-panel {
  width: 224px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  padding-left: 14px;
  border-left: 1px solid var(--line-soft);
}

.progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
}

.progress-num {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.progress-caption {
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.drop-mask {
  position: absolute;
  inset: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2px dashed var(--blue);
  border-radius: var(--radius);
  background: rgba(238, 244, 255, 0.94);
  color: var(--blue);
  font-size: 14px;
  font-weight: 600;
  pointer-events: none;
}

@media (max-width: 1360px) {
  .op-hint {
    display: none;
  }

  .device-select {
    width: 150px;
  }

  .progress-panel {
    width: 190px;
  }
}
</style>
