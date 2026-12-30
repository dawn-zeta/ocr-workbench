import { apiRequest } from './client'
import type { LocalModelInstallStatus } from '@/types/ledger'

export interface ApiLocalModelState {
  engine_id: string
  name: string
  installed: boolean
  status: LocalModelInstallStatus
  progress: number
  phase: string
  message: string
  error: string
  target: string
  required_bytes: number
  bundled: boolean
}

export interface ApiLocalModelsResponse {
  models: ApiLocalModelState[]
  installing_engine_id: string
}

export function fetchLocalModels(): Promise<ApiLocalModelsResponse> {
  return apiRequest<ApiLocalModelsResponse>('/api/models/local')
}

export function installLocalModel(engineId: string): Promise<ApiLocalModelState> {
  return apiRequest<ApiLocalModelState>('/api/models/local/install', {
    method: 'POST',
    body: { engine_id: engineId },
  })
}
