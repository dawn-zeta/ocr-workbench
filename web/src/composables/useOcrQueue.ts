import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { errorMessage } from '@/api/client'
import {
  cancelOcrBatch,
  createOcrBatch,
  fetchOcrBatch,
  retryOcrTask,
  type ApiOcrBatch,
  type ApiOcrTask,
  type ApiOcrTaskStatus,
} from '@/api/ocr'
import type { LedgerDocument, PendingImage } from '@/types/ledger'
import {
  createLedgerDocument,
  documents,
  duplicateMatches,
  workbenchView,
} from '@/store/ledger'
import { activeEngine } from '@/store/engines'
import { createId } from '@/utils/id'
import { buildLedgerDocumentFromOcr } from '@/utils/ocrResult'

const MAX_IMAGE_BYTES = 10 * 1024 * 1024
const MAX_BATCH_FILES = 20
const POLL_INTERVAL_MS = 1500
const SUPPORTED_IMAGE_TYPES = new Set([
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
  'image/gif',
  'image/bmp',
  'image/x-ms-bmp',
])
const SUPPORTED_SUFFIX_RE = /\.(?:jpe?g|png|webp|gif|bmp)$/i

interface RecognitionRun {
  batchId: string
  cancelRequested: boolean
  cancelPromise: Promise<void> | null
  cancelFailed: boolean
  cancelError: unknown
  cancelNotified: boolean
  cancelled: boolean
  cancelResponse: ApiOcrBatch | null
  wake: (() => void) | null
}

export const pendingImages = ref<PendingImage[]>([])
export const recognizing = ref(false)
export const cancelling = ref(false)
export const progressDone = ref(0)
export const progressTotal = ref(0)

const taskIdByPendingId = new Map<string, string>()
const pendingIdByTaskId = new Map<string, string>()
const batchIdByPendingId = new Map<string, string>()
const labelByPendingId = new Map<string, string>()
let currentRun: RecognitionRun | null = null

function createRun(batchId = ''): RecognitionRun {
  return {
    batchId,
    cancelRequested: false,
    cancelPromise: null,
    cancelFailed: false,
    cancelError: null,
    cancelNotified: false,
    cancelled: false,
    cancelResponse: null,
    wake: null,
  }
}

function wakeRun(run: RecognitionRun): void {
  const wake = run.wake
  run.wake = null
  wake?.()
}

function waitForRun(run: RecognitionRun, ms: number): Promise<void> {
  return new Promise((resolve) => {
    let settled = false
    let timer = 0
    const done = () => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      if (run.wake === done) run.wake = null
      resolve()
    }
    timer = window.setTimeout(done, ms)
    run.wake = done
  })
}

function notifyCancelFailure(run: RecognitionRun): void {
  if (!run.cancelFailed || run.cancelNotified) return
  run.cancelNotified = true
  ElMessage.error(`中断识别失败：${errorMessage(run.cancelError)}`)
}

function requestRunCancel(run: RecognitionRun): Promise<void> {
  if (run.cancelPromise) return run.cancelPromise
  run.cancelRequested = true
  if (currentRun === run) cancelling.value = true
  wakeRun(run)
  if (!run.batchId) return Promise.resolve()

  run.cancelFailed = false
  run.cancelError = null
  run.cancelNotified = false
  const promise = cancelOcrBatch(run.batchId)
    .then((batch) => {
      run.cancelled = true
      run.cancelResponse = batch
    })
    .catch((error) => {
      run.cancelFailed = true
      run.cancelError = error
      run.cancelRequested = false
    })
    .finally(() => {
      if (run.cancelFailed) {
        run.cancelPromise = null
        if (currentRun === run) cancelling.value = false
      }
      wakeRun(run)
    })
  run.cancelPromise = promise
  return promise
}

async function waitForCancelResolution(run: RecognitionRun): Promise<void> {
  if (!run.cancelRequested) return
  if (run.cancelPromise) {
    await run.cancelPromise
  } else if (run.batchId) {
    await requestRunCancel(run)
  }
  notifyCancelFailure(run)
}

function releaseRun(run: RecognitionRun): void {
  if (currentRun === run) currentRun = null
  recognizing.value = false
  cancelling.value = false
}

function isActiveTask(task: ApiOcrTask): boolean {
  return task.status === 'queued' || task.status === 'running'
}

function isSupportedImage(file: File): boolean {
  const type = (file.type || '').toLowerCase()
  if (SUPPORTED_IMAGE_TYPES.has(type)) return true
  if (type.startsWith('image/') && SUPPORTED_SUFFIX_RE.test(file.name || '')) return true
  if (!type && SUPPORTED_SUFFIX_RE.test(file.name || '')) return true
  return false
}

function nextLabelStart(): number {
  let max = 0
  for (const doc of documents.value) {
    const match = /^图(\d+)$/.exec(doc.sourceLabel)
    if (match) max = Math.max(max, Number(match[1]))
  }
  return max + 1
}

function forgetPendingMaps(id: string): void {
  const taskId = taskIdByPendingId.get(id)
  if (taskId) pendingIdByTaskId.delete(taskId)
  taskIdByPendingId.delete(id)
  batchIdByPendingId.delete(id)
  labelByPendingId.delete(id)
}

function removePendingItem(id: string): void {
  const index = pendingImages.value.findIndex((item) => item.id === id)
  if (index < 0) return
  const [removed] = pendingImages.value.splice(index, 1)
  if (removed) URL.revokeObjectURL(removed.url)
  forgetPendingMaps(id)
}

function clearQueueWithoutToast(): void {
  for (const item of pendingImages.value) {
    URL.revokeObjectURL(item.url)
    forgetPendingMaps(item.id)
  }
  pendingImages.value = []
  taskIdByPendingId.clear()
  pendingIdByTaskId.clear()
  batchIdByPendingId.clear()
  labelByPendingId.clear()
}

export function addFiles(files: File[]): void {
  if (recognizing.value) {
    ElMessage.info('识别进行中，请等待本轮完成后再添加图片')
    return
  }
  const images = files.filter(isSupportedImage)
  const unsupportedCount = files.length - images.length
  if (unsupportedCount > 0) {
    ElMessage.warning(`已跳过 ${unsupportedCount} 个不支持的文件，请选择 JPG / PNG / WebP / GIF / BMP 图片`)
  }
  if (!images.length) {
    if (files.length && unsupportedCount === 0) {
      ElMessage.warning('请选择图片文件（JPG / PNG / WebP / GIF / BMP）')
    }
    return
  }

  const accepted = images.filter((file) => {
    if (file.size > MAX_IMAGE_BYTES) {
      ElMessage.warning(`图片「${file.name || '未命名图片'}」超过 10MB，已跳过`)
      return false
    }
    return true
  })
  if (!accepted.length) return

  const room = MAX_BATCH_FILES - pendingImages.value.length
  if (room <= 0) {
    ElMessage.warning(`待识别列表最多 ${MAX_BATCH_FILES} 张图片，请先识别或清空后再添加`)
    return
  }
  let limited = accepted
  if (limited.length > room) {
    ElMessage.warning(`单批最多识别 ${MAX_BATCH_FILES} 张图片，本次仅加入前 ${room} 张`)
    limited = limited.slice(0, room)
  }

  const stamp = Date.now()
  const added: PendingImage[] = limited.map((file, index) => {
    const fallbackName = `粘贴图片_${stamp}_${index + 1}.png`
    return {
      id: createId('pending'),
      file,
      url: URL.createObjectURL(file),
      name: file.name?.trim() || fallbackName,
      size: file.size,
      status: 'queued',
    }
  })
  pendingImages.value.push(...added)
  progressDone.value = 0
  progressTotal.value = 0
  ElMessage.success(`已加入 ${added.length} 张图片到待识别列表`)
}

export function removePending(id: string): void {
  if (recognizing.value) return
  removePendingItem(id)
  if (!pendingImages.value.length) {
    progressDone.value = 0
    progressTotal.value = 0
  }
}

export function clearPending(): void {
  if (recognizing.value) return
  clearQueueWithoutToast()
  progressDone.value = 0
  progressTotal.value = 0
}

function applyBatchProgress(batch: ApiOcrBatch): void {
  progressDone.value = batch.done
  progressTotal.value = batch.total
  for (const task of batch.tasks) {
    const pendingId = pendingIdByTaskId.get(task.task_id)
    if (!pendingId) continue
    const target = pendingImages.value.find((item) => item.id === pendingId)
    if (!target) continue
    target.status = task.status as ApiOcrTaskStatus
    if (task.status === 'failed') {
      target.error = task.error || '识别失败，请稍后重试'
    } else if (task.status !== 'running') {
      target.error = undefined
    }
  }
}

function markTargetFailed(target: PendingImage, message: string): void {
  target.status = 'failed'
  target.error = message
}

export async function cancelRecognition(): Promise<void> {
  const run = currentRun
  if (!recognizing.value || !run || cancelling.value) return
  await requestRunCancel(run)
  if (currentRun === run) notifyCancelFailure(run)
}

export async function startRecognition(): Promise<void> {
  if (recognizing.value) return
  if (!pendingImages.value.length) {
    ElMessage.warning('请先添加待识别图片')
    return
  }

  const currentEngine = activeEngine.value
  if (!currentEngine || !currentEngine.enabled) {
    ElMessage.warning('没有可用的识别引擎，请先在“引擎设置”中启用并选择一个引擎')
    return
  }
  if (pendingImages.value.length > MAX_BATCH_FILES) {
    ElMessage.warning(`单批最多识别 ${MAX_BATCH_FILES} 张图片，请先减少或清空待识别列表`)
    return
  }

  const targets = pendingImages.value.slice()
  const labelStart = nextLabelStart()
  targets.forEach((target, index) => {
    forgetPendingMaps(target.id)
    target.status = 'queued'
    target.error = undefined
    labelByPendingId.set(target.id, `图${labelStart + index}`)
  })

  const run = createRun()
  currentRun = run
  recognizing.value = true
  cancelling.value = false
  progressDone.value = 0
  progressTotal.value = targets.length

  let batch: ApiOcrBatch | null = null
  try {
    const created = await createOcrBatch(
      currentEngine.id,
      targets.map((target) => target.file),
    )
    run.batchId = created.batch_id
    created.tasks.forEach((brief, index) => {
      const target = targets[index]
      if (!target) return
      taskIdByPendingId.set(target.id, brief.task_id)
      pendingIdByTaskId.set(brief.task_id, target.id)
      batchIdByPendingId.set(target.id, run.batchId)
      target.status = brief.status
    })

    if (run.cancelRequested) {
      await waitForCancelResolution(run)
    }
    if (run.cancelled && run.cancelResponse) {
      batch = run.cancelResponse
    } else {
      batch = await fetchOcrBatch(run.batchId)
      if (run.cancelRequested) {
        await waitForCancelResolution(run)
      }
      if (run.cancelled && run.cancelResponse) {
        batch = run.cancelResponse
      } else {
        applyBatchProgress(batch)
        while (!run.cancelled && batch.tasks.some(isActiveTask)) {
          await waitForRun(run, POLL_INTERVAL_MS)
          if (run.cancelRequested) {
            await waitForCancelResolution(run)
          }
          if (run.cancelled) break
          const nextBatch = await fetchOcrBatch(run.batchId)
          if (run.cancelRequested) {
            await waitForCancelResolution(run)
          }
          if (run.cancelled) break
          batch = nextBatch
          applyBatchProgress(batch)
        }
      }
    }
  } catch (error) {
    if (run.cancelRequested && run.batchId) {
      await waitForCancelResolution(run)
    }
    if (run.cancelled && run.cancelResponse) {
      batch = run.cancelResponse
    } else {
      const message = errorMessage(error)
      releaseRun(run)
      if (!run.batchId) {
        for (const target of targets) {
          if (taskIdByPendingId.has(target.id)) continue
          target.status = 'queued'
          target.error = undefined
        }
        progressDone.value = 0
        progressTotal.value = 0
        ElMessage.error(`提交识别任务失败：${message}`)
        return
      }
      for (const target of targets) {
        const exists = pendingImages.value.some((item) => item.id === target.id)
        if (!exists) continue
        if (!taskIdByPendingId.has(target.id)) continue
        markTargetFailed(target, `获取识别进度失败：${message}`)
      }
      progressDone.value = batch?.done ?? progressDone.value
      progressTotal.value = batch?.total ?? targets.length
      ElMessage.error(`获取识别进度失败：${message}`)
      return
    }
  }

  if (run.cancelRequested) {
    await waitForCancelResolution(run)
    if (run.cancelled && run.cancelResponse) {
      batch = run.cancelResponse
    }
  }
  if (!batch) {
    releaseRun(run)
    for (const target of targets) {
      if (pendingImages.value.some((item) => item.id === target.id)) {
        markTargetFailed(target, '识别服务未返回可用结果，请稍后重试')
      }
    }
    ElMessage.error('识别服务未返回可用结果，请稍后重试')
    return
  }

  const finalBatch: ApiOcrBatch = batch
  const wasCancelled = finalBatch.tasks.some((task) => task.status === 'cancelled')
  const addedDocs: LedgerDocument[] = []
  const failedMessages: string[] = []
  let failedCount = 0
  let cancelledCount = 0
  const tasksById = new Map<string, ApiOcrTask>()
  for (const task of finalBatch.tasks) tasksById.set(task.task_id, task)

  for (const target of targets) {
    const taskId = taskIdByPendingId.get(target.id)
    if (!taskId) {
      if (wasCancelled) {
        target.status = 'cancelled'
        target.error = undefined
        cancelledCount += 1
      } else {
        markTargetFailed(target, '服务端未返回该图片的识别任务')
        failedCount += 1
      }
      continue
    }
    const task = tasksById.get(taskId)
    if (!task) {
      if (wasCancelled) {
        target.status = 'cancelled'
        target.error = undefined
        cancelledCount += 1
      } else {
        markTargetFailed(target, '服务端未返回该图片的识别结果')
        failedCount += 1
      }
      continue
    }
    if (task.status === 'done' && task.result) {
      const label = labelByPendingId.get(target.id) ?? `图${nextLabelStart()}`
      try {
        const doc = buildLedgerDocumentFromOcr({
          result: task.result,
          file: target.file,
          batchId: run.batchId,
          sourceLabel: label,
        })
        const saved = await createLedgerDocument(doc, target.file)
        addedDocs.push(saved)
        removePendingItem(target.id)
      } catch (error) {
        const message = errorMessage(error)
        markTargetFailed(target, `保存识别结果失败：${message}`)
        failedMessages.push(message)
        failedCount += 1
      }
      continue
    }
    if (task.status === 'failed') {
      const message = task.error || '识别失败，请稍后重试'
      markTargetFailed(target, message)
      failedMessages.push(message)
      failedCount += 1
      continue
    }
    if (task.status === 'cancelled' || wasCancelled) {
      target.status = 'cancelled'
      target.error = undefined
      cancelledCount += 1
      continue
    }
    markTargetFailed(target, '识别服务未返回可用结果，请稍后重试')
    failedCount += 1
  }

  releaseRun(run)

  if (wasCancelled) {
    const total = Math.max(finalBatch.total, targets.length)
    progressTotal.value = total
    progressDone.value = Math.max(0, total - cancelledCount)
    if (addedDocs.length) workbenchView.value = 'ledger'
    const failedPart = failedCount > 0 ? `；另有 ${failedCount} 张失败` : ''
    ElMessage.warning({
      message: `已中断识别，已完成 ${addedDocs.length} 张${
        addedDocs.length ? '并保存到总台账' : ''
      }；未完成 ${cancelledCount} 张已保留在待识别列表${failedPart}`,
      duration: 6000,
    })
    return
  }

  workbenchView.value = 'ledger'

  if (!addedDocs.length) {
    if (failedCount > 0) {
      const detail = failedMessages.find(Boolean)
      ElMessage.error(
        detail
          ? `识别完成，但图片均未能保存到台账：${detail}`
          : `识别完成，但 ${failedCount} 张图片识别失败，请稍后重试`,
      )
    } else {
      ElMessage.warning('识别完成，但没有生成任何单据')
    }
    return
  }

  const duplicateCount = addedDocs.filter((doc) => duplicateMatches.value[doc.id]).length
  const failedText = failedCount > 0 ? `，失败 ${failedCount} 张（可在队列中重试）` : ''
  if (duplicateCount > 0) {
    ElMessage.warning({
      message: `识别完成，${addedDocs.length} 张图片已合并到总台账${failedText}；其中 ${duplicateCount} 张疑似重复，请对照单号、日期、金额和物品核对`,
      duration: 6000,
    })
  } else if (failedCount > 0) {
    ElMessage.warning(`识别完成，成功保存 ${addedDocs.length} 张${failedText}`)
  } else {
    ElMessage.success(`识别完成，${addedDocs.length} 张图片已合并到总台账`)
  }
}

export async function retryPending(id: string): Promise<void> {
  if (recognizing.value) return
  const target = pendingImages.value.find((item) => item.id === id)
  if (!target || target.status !== 'failed') return

  const batchId = batchIdByPendingId.get(id)
  const taskId = taskIdByPendingId.get(id)
  if (!batchId || !taskId) {
    ElMessage.warning('该图片的识别任务记录已失效，请移除后重新加入待识别列表')
    return
  }

  const run = createRun(batchId)
  currentRun = run
  recognizing.value = true
  cancelling.value = false
  progressDone.value = 0
  progressTotal.value = 1
  target.status = 'queued'
  target.error = undefined

  let batch: ApiOcrBatch | null = null
  let task: ApiOcrTask | undefined
  try {
    batch = await fetchOcrBatch(batchId)
    if (run.cancelRequested) await waitForCancelResolution(run)
    if (!run.cancelled) {
      task = batch.tasks.find((item) => item.task_id === taskId)
      if (!task) {
        throw new Error('服务端未找到该识别任务（服务重启后内存任务会清空），请重新加入图片识别')
      }
      if (task.status === 'failed') {
        await retryOcrTask(taskId)
        if (run.cancelRequested) await waitForCancelResolution(run)
        if (!run.cancelled) {
          batch = await fetchOcrBatch(batchId)
          if (run.cancelRequested) await waitForCancelResolution(run)
        }
      }
      if (!run.cancelled) {
        task = batch.tasks.find((item) => item.task_id === taskId)
        if (!task) {
          throw new Error('服务端未找到该识别任务（服务重启后内存任务会清空），请重新加入图片识别')
        }
        while (!run.cancelled && task && isActiveTask(task)) {
          target.status = task.status
          await waitForRun(run, POLL_INTERVAL_MS)
          if (run.cancelRequested) await waitForCancelResolution(run)
          if (run.cancelled) break
          batch = await fetchOcrBatch(batchId)
          if (run.cancelRequested) await waitForCancelResolution(run)
          if (run.cancelled) break
          task = batch.tasks.find((item) => item.task_id === taskId)
        }
      }
    }
  } catch (error) {
    if (run.cancelRequested) await waitForCancelResolution(run)
    if (!run.cancelled) {
      const message = errorMessage(error)
      target.status = 'failed'
      target.error = message
      releaseRun(run)
      ElMessage.error(`重试失败：${message}`)
      return
    }
  }

  if (run.cancelRequested) {
    await waitForCancelResolution(run)
  }
  const finalBatch = run.cancelled && run.cancelResponse ? run.cancelResponse : batch
  if (finalBatch) {
    task = finalBatch.tasks.find((item) => item.task_id === taskId)
    if (task) target.status = task.status
  }
  if (run.cancelled && task?.status !== 'done') {
    target.status = 'cancelled'
    target.error = undefined
    progressDone.value = 0
    progressTotal.value = 1
    releaseRun(run)
    ElMessage.warning('已中断识别，未完成 1 张已保留在待识别列表')
    return
  }

  try {
    if (!task) {
      throw new Error('服务端未找到该识别任务（服务重启后内存任务会清空），请重新加入图片识别')
    }
    if (task.status !== 'done' || !task.result) {
      throw new Error(task.error || '识别任务未返回可用结果')
    }

    const label = labelByPendingId.get(id) ?? `图${nextLabelStart()}`
    labelByPendingId.set(id, label)
    const doc = buildLedgerDocumentFromOcr({
      result: task.result,
      file: target.file,
      batchId,
      sourceLabel: label,
    })
    await createLedgerDocument(doc, target.file)
    removePendingItem(id)
    progressDone.value = 1
    workbenchView.value = 'ledger'
    ElMessage.success(`${label} 重试识别成功并已合并到总台账`)
  } catch (error) {
    const message = errorMessage(error)
    target.status = 'failed'
    target.error = message
    ElMessage.error(`重试失败：${message}`)
  } finally {
    releaseRun(run)
  }
}
