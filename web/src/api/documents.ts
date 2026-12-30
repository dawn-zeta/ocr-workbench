import { apiRequest } from './client'
import { makePlaceholderSvg } from '@/data/sample'
import type {
  AmountMode,
  ArchiveCycle,
  ArchiveSettings,
  DocumentStatus,
  LedgerDocument,
  LedgerItem,
} from '@/types/ledger'
import { sanitizeArchiveSettings } from '@/utils/archive'
import { DEFAULT_TAX_RATE } from '@/utils/money'

export interface ApiDocumentItem {
  id: string
  name: string
  spec: string
  unit: string
  qty: string
  unit_price: string
  amount: number
  recognized_amount: number | null
  tax_rate: string
  diff_confirmed: boolean
  remark: string
}

export interface ApiDocument {
  id: string
  batch_id: string
  filename: string
  source_label: string
  image_url: string
  company_name: string
  customer_name: string
  doc_no: string
  doc_date: string
  default_tax_rate: string
  formula_id: string
  amount_mode: AmountMode
  status: DocumentStatus
  subtotal: number
  tax: number
  total: number
  recognized_total: number | null
  total_diff_confirmed: boolean
  raw_output: string
  raw_engine_name: string
  calculated_at: string | null
  archived_at: string | null
  duplicate_ignored_with: string[]
  created_at: string
  updated_at: string
  items: ApiDocumentItem[]
}

export interface ApiDocumentItemPayload {
  id?: string
  name: string
  spec: string
  unit: string
  qty: string
  unit_price: string
  tax_rate: string
  remark: string
  recognized_amount: number | null
  diff_confirmed: boolean
}

export interface ApiDocumentPayload {
  batch_id: string
  filename: string
  source_label: string
  company_name: string
  customer_name: string
  doc_no: string
  doc_date: string
  default_tax_rate: string
  formula_id: string
  amount_mode: AmountMode
  status: DocumentStatus
  recognized_total: number | null
  total_diff_confirmed: boolean
  raw_output: string
  raw_engine_name: string
  duplicate_ignored_with: string[]
  items: ApiDocumentItemPayload[]
  image_data_url?: string
}

export interface ApiArchiveSettings {
  enabled: boolean
  cycle: ArchiveCycle
  month: number
  day: number
  last_checked_at: string
  last_archive_at: string | null
}

interface ApiDocumentListResponse {
  documents: ApiDocument[]
}

interface ApiArchiveRunResponse {
  archived_count: number
  settings: ApiArchiveSettings
}

export interface ArchiveRunResult {
  archivedCount: number
  settings: ArchiveSettings
}

function mapItem(raw: ApiDocumentItem): LedgerItem {
  return {
    id: String(raw.id),
    name: raw.name ?? '',
    spec: raw.spec ?? '',
    unit: raw.unit ?? '',
    qty: raw.qty ?? '',
    unitPrice: raw.unit_price ?? '',
    taxRate: raw.tax_rate ?? '',
    remark: raw.remark ?? '',
    recognizedAmountCents: raw.recognized_amount ?? null,
    diffConfirmed: Boolean(raw.diff_confirmed),
  }
}

export function mapDocument(raw: ApiDocument): LedgerDocument {
  const sourceLabel = raw.source_label || `图${raw.id}`
  const imageUrl =
    raw.image_url && !raw.image_url.startsWith('blob:')
      ? raw.image_url
      : makePlaceholderSvg(sourceLabel, raw.filename)
  return {
    id: String(raw.id),
    batchId: raw.batch_id ?? '',
    filename: raw.filename ?? '',
    sourceLabel,
    imageUrl,
    companyName: raw.company_name ?? '',
    customerName: raw.customer_name ?? '',
    docNo: raw.doc_no ?? '',
    docDate: raw.doc_date ?? '',
    defaultTaxRate: raw.default_tax_rate ?? DEFAULT_TAX_RATE,
    formulaId: raw.formula_id || 'standard',
    amountMode: raw.amount_mode === 'inclusive' ? 'inclusive' : 'exclusive',
    status: raw.status === 'calculated' ? 'calculated' : 'pending',
    recognizedTotalCents: raw.recognized_total ?? null,
    totalDiffConfirmed: Boolean(raw.total_diff_confirmed),
    rawOutput: raw.raw_output ?? '',
    rawEngineName: raw.raw_engine_name ?? '',
    items: (raw.items ?? []).map(mapItem),
    calculatedAt: raw.calculated_at ?? null,
    archivedAt: raw.archived_at ?? null,
    duplicateIgnoredWith: Array.isArray(raw.duplicate_ignored_with)
      ? raw.duplicate_ignored_with.filter((id): id is string => typeof id === 'string')
      : [],
  }
}

export function toDocumentPayload(doc: LedgerDocument): ApiDocumentPayload {
  return {
    batch_id: doc.batchId,
    filename: doc.filename,
    source_label: doc.sourceLabel,
    company_name: doc.companyName,
    customer_name: doc.customerName,
    doc_no: doc.docNo,
    doc_date: doc.docDate,
    default_tax_rate: doc.defaultTaxRate,
    formula_id: doc.formulaId || 'standard',
    amount_mode: doc.amountMode,
    status: doc.status,
    recognized_total: doc.recognizedTotalCents,
    total_diff_confirmed: doc.totalDiffConfirmed,
    raw_output: doc.rawOutput,
    raw_engine_name: doc.rawEngineName,
    duplicate_ignored_with: doc.duplicateIgnoredWith ?? [],
    items: doc.items.map((item) => ({
      id: item.id,
      name: item.name,
      spec: item.spec,
      unit: item.unit,
      qty: item.qty,
      unit_price: item.unitPrice,
      tax_rate: item.taxRate,
      remark: item.remark,
      recognized_amount: item.recognizedAmountCents,
      diff_confirmed: item.diffConfirmed,
    })),
  }
}

function mapArchiveSettings(raw: ApiArchiveSettings): ArchiveSettings {
  return sanitizeArchiveSettings({
    enabled: raw.enabled,
    cycle: raw.cycle,
    month: raw.month,
    day: raw.day,
    lastCheckedAt: raw.last_checked_at,
    lastArchiveAt: raw.last_archive_at,
  })
}

export async function fetchDocuments(): Promise<LedgerDocument[]> {
  const response = await apiRequest<ApiDocumentListResponse>('/api/documents')
  return (response.documents ?? []).map(mapDocument)
}

export async function createDocument(
  doc: LedgerDocument,
  imageDataUrl?: string,
): Promise<LedgerDocument> {
  const payload = toDocumentPayload(doc)
  if (imageDataUrl) payload.image_data_url = imageDataUrl
  const response = await apiRequest<ApiDocument>('/api/documents', {
    method: 'POST',
    body: payload,
  })
  return mapDocument(response)
}

export async function updateDocument(
  docId: string,
  payload: ApiDocumentPayload,
): Promise<LedgerDocument> {
  const response = await apiRequest<ApiDocument>(
    `/api/documents/${encodeURIComponent(docId)}`,
    {
      method: 'PUT',
      body: payload,
    },
  )
  return mapDocument(response)
}

export function deleteDocument(docId: string): Promise<void> {
  return apiRequest<void>(`/api/documents/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  })
}

export async function restoreDocument(docId: string): Promise<LedgerDocument> {
  const response = await apiRequest<ApiDocument>(
    `/api/documents/${encodeURIComponent(docId)}/restore`,
    { method: 'POST' },
  )
  return mapDocument(response)
}

export async function fetchArchiveSettings(): Promise<ArchiveSettings> {
  const response = await apiRequest<ApiArchiveSettings>('/api/archive/settings')
  return mapArchiveSettings(response)
}

export async function updateArchiveSettings(
  settings: Pick<ArchiveSettings, 'enabled' | 'cycle' | 'month' | 'day'>,
): Promise<ArchiveSettings> {
  const response = await apiRequest<ApiArchiveSettings>('/api/archive/settings', {
    method: 'PUT',
    body: {
      enabled: settings.enabled,
      cycle: settings.cycle,
      month: settings.month,
      day: settings.day,
    },
  })
  return mapArchiveSettings(response)
}

export async function runArchive(force: boolean): Promise<ArchiveRunResult> {
  const response = await apiRequest<ApiArchiveRunResponse>('/api/archive/run', {
    method: 'POST',
    body: { force },
  })
  return {
    archivedCount: Number(response.archived_count ?? 0),
    settings: mapArchiveSettings(response.settings),
  }
}

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('读取图片文件失败，请重新选择'))
    reader.readAsDataURL(file)
  })
}
