import { apiRequest } from './client'

export type ApiOcrTaskStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
export type ApiOcrBatchStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface ApiOcrTable {
  cells: string[][]
}

export interface ApiOcrTaskResult {
  markdown: string
  tables: ApiOcrTable[]
  raw_text?: string
  engine_name?: string
}

export interface ApiOcrTaskBrief {
  task_id: string
  filename: string
  status: ApiOcrTaskStatus
}

export interface ApiOcrTask {
  task_id: string
  filename: string
  status: ApiOcrTaskStatus
  elapsed_ms: number | null
  result: ApiOcrTaskResult | null
  error: string | null
}

export interface ApiOcrBatchCreateResponse {
  batch_id: string
  tasks: ApiOcrTaskBrief[]
}

export interface ApiOcrBatch {
  batch_id: string
  status: ApiOcrBatchStatus
  done: number
  total: number
  tasks: ApiOcrTask[]
}

export function createOcrBatch(
  engineId: string,
  files: File[],
): Promise<ApiOcrBatchCreateResponse> {
  const form = new FormData()
  form.append('engine', engineId)
  for (const file of files) {
    form.append('files[]', file, file.name || 'image.png')
  }
  return apiRequest<ApiOcrBatchCreateResponse>('/api/ocr/batches', {
    method: 'POST',
    body: form,
  })
}

export function fetchOcrBatch(batchId: string): Promise<ApiOcrBatch> {
  return apiRequest<ApiOcrBatch>(`/api/ocr/batches/${encodeURIComponent(batchId)}`)
}

export function cancelOcrBatch(batchId: string): Promise<ApiOcrBatch> {
  return apiRequest<ApiOcrBatch>(`/api/ocr/batches/${encodeURIComponent(batchId)}/cancel`, {
    method: 'POST',
  })
}

export function retryOcrTask(taskId: string): Promise<ApiOcrTask> {
  return apiRequest<ApiOcrTask>(`/api/tasks/${encodeURIComponent(taskId)}/retry`, {
    method: 'POST',
  })
}

export function taskImageUrl(taskId: string): string {
  return `/api/tasks/${encodeURIComponent(taskId)}/image`
}
