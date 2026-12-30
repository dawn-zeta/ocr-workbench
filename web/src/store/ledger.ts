import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import * as documentsApi from '@/api/documents'
import { errorMessage } from '@/api/client'
import type {
  ArchiveSettings,
  DocumentCalc,
  DuplicateMatch,
  LedgerDocument,
  LedgerItem,
  PageKey,
  SaveResult,
  WorkbenchView,
} from '@/types/ledger'
import { calcDocument, DEFAULT_TAX_RATE } from '@/utils/money'
import { groupDocumentsByCompany, normalizeCompanyName } from '@/utils/companyGroups'
import type { CompanyGroupBase } from '@/utils/companyGroups'
import { makePlaceholderSvg } from '@/data/sample'
import { createId } from '@/utils/id'
import { createDefaultArchiveSettings } from '@/utils/archive'
import { findDuplicateMatches } from '@/utils/duplicates'

export interface CompanyGroup extends CompanyGroupBase {
  itemCount: number
  subtotalCents: number
  taxCents: number
  totalCents: number
  issueCount: number
  duplicateCount: number
  pendingDocumentCount: number
  calculatedDocumentCount: number
}

export interface LedgerSummary {
  subtotalCents: number
  taxCents: number
  totalCents: number
  missingCount: number
  rowDiffPendingCount: number
  totalDiffPendingCount: number
  diffPendingCount: number
  duplicateCount: number
  issueCount: number
  companyCount: number
  documentCount: number
  pendingDocumentCount: number
  calculatedDocumentCount: number
  archivedCount: number
}

export interface StatsSummary {
  companyCount: number
  totalDocumentCount: number
  activeDocumentCount: number
  archivedDocumentCount: number
  pendingDocumentCount: number
  calculatedDocumentCount: number
  subtotalCents: number
  taxCents: number
  totalCents: number
}

function normalizeDocument(doc: LedgerDocument): LedgerDocument {
  return {
    ...doc,
    companyName: typeof doc.companyName === 'string' ? doc.companyName : '',
    customerName: typeof doc.customerName === 'string' ? doc.customerName : '',
    defaultTaxRate:
      typeof doc.defaultTaxRate === 'string' ? doc.defaultTaxRate : DEFAULT_TAX_RATE,
    formulaId: doc.formulaId || 'standard',
    imageUrl:
      doc.imageUrl && !doc.imageUrl.startsWith('blob:')
        ? doc.imageUrl
        : makePlaceholderSvg(doc.sourceLabel, doc.filename),
    calculatedAt: typeof doc.calculatedAt === 'string' ? doc.calculatedAt : null,
    rawOutput: typeof doc.rawOutput === 'string' ? doc.rawOutput : '',
    rawEngineName: typeof doc.rawEngineName === 'string' ? doc.rawEngineName : '',
    archivedAt: typeof doc.archivedAt === 'string' ? doc.archivedAt : null,
    duplicateIgnoredWith: Array.isArray(doc.duplicateIgnoredWith)
      ? doc.duplicateIgnoredWith.filter((id): id is string => typeof id === 'string')
      : [],
  }
}

export const documents = ref<LedgerDocument[]>([])
export const activePage = ref<PageKey>('workbench')
export const workbenchView = ref<WorkbenchView>('ledger')
export const selectedDocId = ref<string | null>(null)
export const draftSavedAt = ref('')
export const archiveSettings = ref<ArchiveSettings>(createDefaultArchiveSettings())
export const ledgerLoading = ref(false)
export const ledgerLoaded = ref(false)
export const ledgerError = ref('')
export const ledgerSaveError = ref('')

export const docCalcs = computed<Record<string, DocumentCalc>>(() => {
  const map: Record<string, DocumentCalc> = {}
  for (const doc of documents.value) {
    map[doc.id] = calcDocument(doc)
  }
  return map
})

export const activeDocuments = computed<LedgerDocument[]>(() =>
  documents.value.filter((doc) => !doc.archivedAt),
)

export const archivedDocuments = computed<LedgerDocument[]>(() =>
  documents.value.filter((doc) => !!doc.archivedAt),
)

export const duplicateMatches = computed<Record<string, DuplicateMatch>>(() =>
  findDuplicateMatches(documents.value, docCalcs.value),
)

export const companyGroups = computed<CompanyGroup[]>(() => {
  return groupDocumentsByCompany(activeDocuments.value).map((group) => {
    let itemCount = 0
    let subtotalCents = 0
    let taxCents = 0
    let totalCents = 0
    let issueCount = 0
    let duplicateCount = 0
    let pendingDocumentCount = 0
    let calculatedDocumentCount = 0

    for (const doc of group.docs) {
      itemCount += doc.items.length
      const calc = docCalcs.value[doc.id]
      if (calc) {
        subtotalCents += calc.subtotalCents
        taxCents += calc.taxCents
        totalCents += calc.totalCents
        issueCount += calc.issueCount
      }
      if (duplicateMatches.value[doc.id]) {
        duplicateCount += 1
        issueCount += 1
      }
      if (doc.status === 'pending') pendingDocumentCount += 1
      else calculatedDocumentCount += 1
    }

    return {
      ...group,
      itemCount,
      subtotalCents,
      taxCents,
      totalCents,
      issueCount,
      duplicateCount,
      pendingDocumentCount,
      calculatedDocumentCount,
    }
  })
})

export const ledgerSummary = computed<LedgerSummary>(() => {
  let subtotalCents = 0
  let taxCents = 0
  let totalCents = 0
  let missingCount = 0
  let rowDiffPendingCount = 0
  let totalDiffPendingCount = 0
  let duplicateCount = 0
  let pendingDocumentCount = 0
  let calculatedDocumentCount = 0

  for (const doc of activeDocuments.value) {
    const calc = docCalcs.value[doc.id]
    if (!calc) continue
    subtotalCents += calc.subtotalCents
    taxCents += calc.taxCents
    totalCents += calc.totalCents
    missingCount += calc.missingCount
    rowDiffPendingCount += calc.rowDiffPendingCount
    if (calc.totalDiffPending) totalDiffPendingCount += 1
    if (duplicateMatches.value[doc.id]) duplicateCount += 1
    if (doc.status === 'pending') pendingDocumentCount += 1
    else calculatedDocumentCount += 1
  }

  const diffPendingCount = rowDiffPendingCount + totalDiffPendingCount
  return {
    subtotalCents,
    taxCents,
    totalCents,
    missingCount,
    rowDiffPendingCount,
    totalDiffPendingCount,
    diffPendingCount,
    duplicateCount,
    issueCount: missingCount + diffPendingCount + duplicateCount,
    companyCount: companyGroups.value.length,
    documentCount: activeDocuments.value.length,
    pendingDocumentCount,
    calculatedDocumentCount,
    archivedCount: archivedDocuments.value.length,
  }
})

export const statsSummary = computed<StatsSummary>(() => {
  let subtotalCents = 0
  let taxCents = 0
  let totalCents = 0
  let pendingDocumentCount = 0
  let calculatedDocumentCount = 0
  for (const doc of documents.value) {
    const calc = docCalcs.value[doc.id]
    if (!calc) continue
    subtotalCents += calc.subtotalCents
    taxCents += calc.taxCents
    totalCents += calc.totalCents
    if (doc.status === 'pending') pendingDocumentCount += 1
    else calculatedDocumentCount += 1
  }
  return {
    companyCount: groupDocumentsByCompany(documents.value).length,
    totalDocumentCount: documents.value.length,
    activeDocumentCount: activeDocuments.value.length,
    archivedDocumentCount: archivedDocuments.value.length,
    pendingDocumentCount,
    calculatedDocumentCount,
    subtotalCents,
    taxCents,
    totalCents,
  }
})

export const archiveEligibleCount = computed(
  () => activeDocuments.value.filter((doc) => doc.status === 'calculated').length,
)

const dirtyIds = new Set<string>()
const saveQueues = new Map<string, Promise<void>>()
let saveTimer: ReturnType<typeof setTimeout> | null = null
let retryTimer: ReturnType<typeof setTimeout> | null = null
let saveErrorNotified = false

function isLocalBusy(): boolean {
  return dirtyIds.size > 0 || saveQueues.size > 0 || saveTimer !== null
}

function notifySaveError(error: unknown): void {
  const message = errorMessage(error)
  ledgerSaveError.value = message
  if (!saveErrorNotified) {
    saveErrorNotified = true
    ElMessage.error(`保存到数据库失败：${message}`)
  }
}

function enqueueDocSave(docId: string): Promise<void> {
  const previous = saveQueues.get(docId) ?? Promise.resolve()
  const task = previous
    .catch(() => undefined)
    .then(async () => {
      const doc = documents.value.find((item) => item.id === docId)
      if (!doc || doc.archivedAt) return
      try {
        await documentsApi.updateDocument(docId, documentsApi.toDocumentPayload(doc))
        draftSavedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
        ledgerSaveError.value = ''
        saveErrorNotified = false
      } catch (error) {
        dirtyIds.add(docId)
        notifySaveError(error)
        throw error
      }
    })
  saveQueues.set(docId, task)
  task
    .finally(() => {
      if (saveQueues.get(docId) === task) saveQueues.delete(docId)
    })
    .catch(() => undefined)
  return task
}

async function flushDirtyDocs(): Promise<void> {
  if (saveTimer) {
    clearTimeout(saveTimer)
    saveTimer = null
  }
  const ids = Array.from(dirtyIds)
  dirtyIds.clear()
  let firstError: unknown = null
  for (const docId of ids) {
    try {
      await enqueueDocSave(docId)
    } catch (error) {
      if (firstError === null) firstError = error
    }
  }
  if (firstError !== null) throw firstError
}

async function flushPendingSaves(): Promise<void> {
  if (saveTimer) {
    clearTimeout(saveTimer)
    saveTimer = null
  }
  if (retryTimer) {
    clearTimeout(retryTimer)
    retryTimer = null
  }
  await flushDirtyDocs()
  const inFlight = Array.from(saveQueues.values())
  if (inFlight.length) await Promise.all(inFlight)
  if (dirtyIds.size) await flushDirtyDocs()
}

function scheduleRetry(): void {
  if (retryTimer) return
  retryTimer = setTimeout(() => {
    retryTimer = null
    if (!dirtyIds.size) return
    void flushDirtyDocs().catch(() => scheduleRetry())
  }, 3000)
}

function schedulePersist(docOrId: LedgerDocument | string): void {
  const docId = typeof docOrId === 'string' ? docOrId : docOrId.id
  if (!docId) return
  dirtyIds.add(docId)
  if (saveTimer) clearTimeout(saveTimer)
  saveTimer = setTimeout(() => {
    saveTimer = null
    void flushDirtyDocs().catch(() => scheduleRetry())
  }, 400)
}

function applyLoadedData(docs: LedgerDocument[], settings: ArchiveSettings): void {
  documents.value = docs.map(normalizeDocument)
  archiveSettings.value = settings
  const active = documents.value.filter((doc) => !doc.archivedAt)
  if (!selectedDocId.value || !active.some((doc) => doc.id === selectedDocId.value)) {
    selectedDocId.value = active[0]?.id ?? null
  }
  if (!active.length) workbenchView.value = 'ledger'
}

let pendingLoad: Promise<void> | null = null

export function loadLedger(): Promise<void> {
  if (pendingLoad) return pendingLoad
  ledgerLoading.value = true
  ledgerError.value = ''
  pendingLoad = Promise.all([
    documentsApi.fetchDocuments(),
    documentsApi.fetchArchiveSettings(),
  ])
    .then(([docs, settings]) => {
      applyLoadedData(docs, settings)
      ledgerLoaded.value = true
      ledgerError.value = ''
      void runAutoArchiveIfDue()
    })
    .catch((error: unknown) => {
      ledgerError.value = errorMessage(error)
      if (!ledgerLoaded.value) {
        documents.value = []
        selectedDocId.value = null
      }
      throw error
    })
    .finally(() => {
      ledgerLoading.value = false
      pendingLoad = null
    })
  return pendingLoad
}

export async function refreshLedgerFromDb(options: { silent?: boolean } = {}): Promise<void> {
  if (isLocalBusy()) return
  try {
    const [docs, settings] = await Promise.all([
      documentsApi.fetchDocuments(),
      documentsApi.fetchArchiveSettings(),
    ])
    if (isLocalBusy()) return
    applyLoadedData(docs, settings)
    ledgerError.value = ''
  } catch (error) {
    if (!options.silent) {
      ledgerError.value = errorMessage(error)
      throw error
    }
  }
}

function resetDuplicateIgnored(doc: LedgerDocument): void {
  if (doc.duplicateIgnoredWith?.length) doc.duplicateIgnoredWith = []
  for (const other of documents.value) {
    if (!other.duplicateIgnoredWith?.includes(doc.id)) continue
    other.duplicateIgnoredWith = other.duplicateIgnoredWith.filter((id) => id !== doc.id)
    schedulePersist(other)
  }
}

export function markDocEdited(doc: LedgerDocument): void {
  doc.status = 'pending'
  doc.calculatedAt = null
  resetDuplicateIgnored(doc)
  schedulePersist(doc)
}

export function renameCompany(group: CompanyGroup, rawName: string): void {
  const name = normalizeCompanyName(rawName)
  for (const doc of group.docs) {
    if (doc.companyName === name) continue
    doc.companyName = name
    doc.status = 'pending'
    doc.calculatedAt = null
    resetDuplicateIgnored(doc)
    schedulePersist(doc)
  }
}

export function markModeChanged(doc: LedgerDocument): void {
  doc.status = 'pending'
  doc.calculatedAt = null
  doc.totalDiffConfirmed = false
  resetDuplicateIgnored(doc)
  schedulePersist(doc)
}

export function markItemEdited(
  doc: LedgerDocument,
  item: LedgerItem,
  field: 'name' | 'spec' | 'unit' | 'qty' | 'unitPrice' | 'taxRate' | 'remark',
): void {
  doc.status = 'pending'
  doc.calculatedAt = null
  resetDuplicateIgnored(doc)
  if (field === 'qty' || field === 'unitPrice') {
    item.diffConfirmed = false
    doc.totalDiffConfirmed = false
  } else if (field === 'taxRate') {
    doc.totalDiffConfirmed = false
  }
  schedulePersist(doc)
}

export function confirmLineDiff(doc: LedgerDocument, item: LedgerItem): void {
  item.diffConfirmed = true
  doc.status = 'pending'
  doc.calculatedAt = null
  schedulePersist(doc)
}

export function confirmTotalDiff(doc: LedgerDocument): void {
  doc.totalDiffConfirmed = true
  doc.status = 'pending'
  doc.calculatedAt = null
  schedulePersist(doc)
}

export function confirmNotDuplicate(docId: string, otherId: string): void {
  if (!otherId) return
  const doc = documents.value.find((item) => item.id === docId)
  if (!doc) return
  const ignored = new Set(doc.duplicateIgnoredWith ?? [])
  ignored.add(otherId)
  doc.duplicateIgnoredWith = Array.from(ignored)
  schedulePersist(doc)
}

export function addLedgerItem(doc: LedgerDocument): void {
  doc.items.push({
    id: createId('item'),
    name: '',
    spec: '',
    unit: '',
    qty: '1',
    unitPrice: '',
    taxRate: doc.defaultTaxRate,
    remark: '',
    recognizedAmountCents: null,
    diffConfirmed: false,
  })
  doc.status = 'pending'
  doc.calculatedAt = null
  doc.totalDiffConfirmed = false
  resetDuplicateIgnored(doc)
  schedulePersist(doc)
}

export function removeLedgerItem(doc: LedgerDocument, itemId: string): void {
  const index = doc.items.findIndex((item) => item.id === itemId)
  if (index < 0) return
  doc.items.splice(index, 1)
  doc.status = 'pending'
  doc.calculatedAt = null
  doc.totalDiffConfirmed = false
  resetDuplicateIgnored(doc)
  schedulePersist(doc)
}

export function selectReview(docId: string): void {
  selectedDocId.value = docId
  workbenchView.value = 'review'
  activePage.value = 'workbench'
}

export function openWorkbench(): void {
  activePage.value = 'workbench'
}

export async function removeDocument(docId: string): Promise<void> {
  dirtyIds.delete(docId)
  const inFlight = saveQueues.get(docId)
  if (inFlight) await inFlight.catch(() => undefined)
  await documentsApi.deleteDocument(docId)
  const index = documents.value.findIndex((doc) => doc.id === docId)
  if (index < 0) return
  documents.value.splice(index, 1)
  if (selectedDocId.value === docId) {
    selectedDocId.value = activeDocuments.value[0]?.id ?? null
  }
  if (!activeDocuments.value.length) {
    workbenchView.value = 'ledger'
  }
}

export async function createLedgerDocument(
  doc: LedgerDocument,
  file?: File,
): Promise<LedgerDocument> {
  const imageDataUrl = file ? await documentsApi.fileToDataUrl(file) : undefined
  const saved = normalizeDocument(await documentsApi.createDocument(doc, imageDataUrl))
  documents.value.push(saved)
  if (!selectedDocId.value) selectedDocId.value = saved.id
  return saved
}

export async function saveCalculated(scope: 'all' | string): Promise<SaveResult> {
  const active = activeDocuments.value
  if (!active.length) {
    return { ok: false, message: '当前没有可保存的单据' }
  }
  const targets = scope === 'all' ? active : active.filter((doc) => doc.id === scope)
  if (!targets.length) {
    return { ok: false, message: '未找到要保存的单据' }
  }

  let missingCount = 0
  let diffCount = 0
  let duplicateCount = 0
  for (const doc of targets) {
    const calc = docCalcs.value[doc.id]
    if (!calc) continue
    missingCount += calc.missingCount
    diffCount += calc.rowDiffPendingCount + (calc.totalDiffPending ? 1 : 0)
    if (duplicateMatches.value[doc.id]) duplicateCount += 1
  }

  if (missingCount || diffCount || duplicateCount) {
    const parts: string[] = []
    if (diffCount) parts.push(`${diffCount} 处差异待确认`)
    if (missingCount) parts.push(`${missingCount} 项必填为空`)
    if (duplicateCount) parts.push(`${duplicateCount} 张疑似重复待确认`)
    return { ok: false, message: `请先处理校验问题后再保存：${parts.join('、')}` }
  }

  const previous = targets.map((doc) => ({
    doc,
    status: doc.status,
    calculatedAt: doc.calculatedAt ?? null,
  }))
  const nowIso = new Date().toISOString()
  for (const doc of targets) {
    doc.status = 'calculated'
    doc.calculatedAt = nowIso
  }
  for (const doc of targets) schedulePersist(doc)
  try {
    await flushPendingSaves()
  } catch (error) {
    for (const snapshot of previous) {
      if (snapshot.doc.calculatedAt === nowIso) {
        snapshot.doc.status = snapshot.status
        snapshot.doc.calculatedAt = snapshot.calculatedAt
      }
    }
    for (const doc of targets) schedulePersist(doc)
    return { ok: false, message: `保存到数据库失败：${errorMessage(error)}` }
  }
  return {
    ok: true,
    message:
      scope === 'all'
        ? `已保存 ${targets.length} 张单据的核算结果`
        : `已保存 ${targets[0].sourceLabel} 的核算结果`,
  }
}

let autoArchivePromise: Promise<number> | null = null

export function runAutoArchiveIfDue(): Promise<number> {
  if (autoArchivePromise) return autoArchivePromise
  if (!ledgerLoaded.value || isLocalBusy()) return Promise.resolve(0)
  autoArchivePromise = (async () => {
    try {
      const result = await documentsApi.runArchive(false)
      archiveSettings.value = result.settings
      if (result.archivedCount > 0) {
        await refreshLedgerFromDb({ silent: true })
      }
      return result.archivedCount
    } catch {
      return 0
    } finally {
      autoArchivePromise = null
    }
  })()
  return autoArchivePromise
}

export async function archiveCalculatedNow(): Promise<number> {
  await flushPendingSaves()
  const result = await documentsApi.runArchive(true)
  archiveSettings.value = result.settings
  await refreshLedgerFromDb()
  return result.archivedCount
}

export async function restoreArchivedDocument(docId: string): Promise<boolean> {
  const doc = documents.value.find((item) => item.id === docId)
  if (!doc || !doc.archivedAt) return false
  const restored = normalizeDocument(await documentsApi.restoreDocument(docId))
  const index = documents.value.findIndex((item) => item.id === docId)
  if (index >= 0) documents.value[index] = restored
  if (!selectedDocId.value) selectedDocId.value = restored.id
  return true
}

export async function setArchiveEnabled(enabled: boolean): Promise<void> {
  const previous = { ...archiveSettings.value }
  archiveSettings.value = {
    ...previous,
    enabled,
    lastCheckedAt: new Date().toISOString(),
  }
  try {
    archiveSettings.value = await documentsApi.updateArchiveSettings(archiveSettings.value)
  } catch (error) {
    archiveSettings.value = previous
    throw error
  }
}

export async function setArchiveSchedule(
  patch: Partial<Pick<ArchiveSettings, 'cycle' | 'month' | 'day'>>,
): Promise<void> {
  const previous = { ...archiveSettings.value }
  const next: ArchiveSettings = {
    ...previous,
    cycle: patch.cycle ?? previous.cycle,
    month:
      typeof patch.month === 'number'
        ? Math.min(12, Math.max(1, Math.trunc(patch.month)))
        : previous.month,
    day:
      typeof patch.day === 'number'
        ? Math.min(28, Math.max(1, Math.trunc(patch.day)))
        : previous.day,
    lastCheckedAt: new Date().toISOString(),
  }
  archiveSettings.value = next
  try {
    archiveSettings.value = await documentsApi.updateArchiveSettings(next)
  } catch (error) {
    archiveSettings.value = previous
    throw error
  }
}

async function syncFromServerWhenVisible(): Promise<void> {
  if (!ledgerLoaded.value) return
  await refreshLedgerFromDb({ silent: true })
  await runAutoArchiveIfDue()
}

if (typeof window !== 'undefined') {
  window.setInterval(() => {
    void runAutoArchiveIfDue()
  }, 30_000)
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') void syncFromServerWhenVisible()
    })
  }
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) void syncFromServerWhenVisible()
  })
}
