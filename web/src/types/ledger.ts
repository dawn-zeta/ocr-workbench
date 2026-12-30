export type AmountMode = 'exclusive' | 'inclusive'
export type DocumentStatus = 'pending' | 'calculated'
export type WorkbenchView = 'ledger' | 'review'
export type PageKey = 'workbench' | 'stats' | 'engines'
export type EngineProvider = 'local' | 'cloud' | 'custom'
export type EngineStatusTone = 'ready' | 'idle' | 'warn'
export type LocalModelInstallStatus = 'installed' | 'missing' | 'installing' | 'error'
export type ArchiveCycle = 'monthly' | 'yearly'

export interface LocalModelStatus {
  installed: boolean
  path: string
  reason: string
}

export interface LocalModelInstallState {
  engineId: string
  name: string
  installed: boolean
  status: LocalModelInstallStatus
  progress: number
  phase: string
  message: string
  error: string
  target: string
  requiredBytes: number
  bundled: boolean
}

export interface OcrEngineConfig {
  id: string
  name: string
  provider: EngineProvider
  endpoint: string
  model: string
  timeoutSec: number
  enabled: boolean
  builtin: boolean
  note: string
  hasKey: boolean
  status: EngineStatusTone
  statusText: string
  statusHint: string
}

export interface ArchiveSettings {
  enabled: boolean
  cycle: ArchiveCycle
  month: number
  day: number
  lastCheckedAt: string
  lastArchiveAt: string | null
}

export interface DuplicateMatch {
  otherId: string
  otherLabel: string
  otherNo: string
  otherDate: string
  otherTotalCents: number
  otherArchived: boolean
  sameNo: boolean
  sameDate: boolean
  sameAmount: boolean
  itemOverlap: number
  reasons: string[]
}

export interface LedgerItem {
  id: string
  name: string
  spec: string
  unit: string
  qty: string
  unitPrice: string
  taxRate: string
  remark: string
  recognizedAmountCents: number | null
  diffConfirmed: boolean
}

export interface LedgerDocument {
  id: string
  batchId: string
  filename: string
  sourceLabel: string
  imageUrl: string
  companyName: string
  customerName: string
  docNo: string
  docDate: string
  defaultTaxRate: string
  formulaId: string
  amountMode: AmountMode
  status: DocumentStatus
  recognizedTotalCents: number | null
  totalDiffConfirmed: boolean
  rawOutput: string
  rawEngineName: string
  items: LedgerItem[]
  calculatedAt?: string | null
  archivedAt?: string | null
  duplicateIgnoredWith?: string[]
}

export interface LineCalc {
  amountCents: bigint | null
  netCents: bigint | null
  taxCents: bigint | null
  grossCents: bigint | null
  missingFields: string[]
  diffCents: number | null
  diffPending: boolean
}

export interface DocumentCalc {
  lines: Record<string, LineCalc>
  subtotalCents: number
  taxCents: number
  totalCents: number
  missingCount: number
  rowDiffPendingCount: number
  totalDiffCents: number | null
  totalDiffPending: boolean
  issueCount: number
}

export interface PendingImage {
  id: string
  file: File
  url: string
  name: string
  size: number
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  error?: string
}

export interface SaveResult {
  ok: boolean
  message: string
}
