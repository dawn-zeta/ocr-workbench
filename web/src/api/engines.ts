import { apiRequest } from './client'
import type { EngineProvider, EngineStatusTone, LocalModelStatus } from '@/types/ledger'

export interface ApiEngine {
  id: string
  name: string
  provider: EngineProvider
  endpoint: string
  model: string
  timeout_sec: number
  enabled: boolean
  builtin: boolean
  note: string
  has_key: boolean
  status: EngineStatusTone
  status_text: string
  status_hint: string
}

export interface ApiEnginesResponse {
  engines: ApiEngine[]
  active_engine_id: string
  enabled_count: number
  total_count: number
  local_model: LocalModelStatus
}

export interface EnginePayload {
  name: string
  provider: EngineProvider
  endpoint: string
  model: string
  timeout_sec: number
  enabled: boolean
  note: string
  api_key?: string
}

export function fetchEngines(): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>('/api/engines')
}

export function createEngine(payload: EnginePayload): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>('/api/engines', { method: 'POST', body: payload })
}

export function updateEngine(id: string, payload: EnginePayload): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>(`/api/engines/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: payload,
  })
}

export function deleteEngine(id: string): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>(`/api/engines/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  })
}

export function activateEngine(id: string): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>(`/api/engines/${encodeURIComponent(id)}/activate`, {
    method: 'POST',
  })
}

export function resetEngines(): Promise<ApiEnginesResponse> {
  return apiRequest<ApiEnginesResponse>('/api/engines/reset', { method: 'POST' })
}
