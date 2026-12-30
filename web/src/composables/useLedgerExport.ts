import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { activeDocuments, docCalcs, duplicateMatches } from '@/store/ledger'
import type { CompanyGroup } from '@/store/ledger'
import type { LedgerDocument } from '@/types/ledger'
import { exportLedgerXlsx } from '@/utils/exportLedgerXlsx'

interface ExportRequest {
  docs: LedgerDocument[]
  companyName?: string
}

interface IssueCounts {
  diff: number
  missing: number
  duplicate: number
}

function collectIssues(docs: LedgerDocument[]): IssueCounts {
  let diff = 0
  let missing = 0
  let duplicate = 0
  for (const doc of docs) {
    const calc = docCalcs.value[doc.id]
    if (calc) {
      missing += calc.missingCount
      diff += calc.rowDiffPendingCount + (calc.totalDiffPending ? 1 : 0)
    }
    if (duplicateMatches.value[doc.id]) duplicate += 1
  }
  return { diff, missing, duplicate }
}

export function useLedgerExport() {
  const showWarning = ref(false)
  const pendingRequest = ref<ExportRequest | null>(null)

  const warningIssueText = computed(() => {
    const counts = collectIssues(pendingRequest.value?.docs ?? activeDocuments.value)
    const parts: string[] = []
    if (counts.diff > 0) parts.push(`${counts.diff} 处差异待确认`)
    if (counts.missing > 0) parts.push(`${counts.missing} 项必填为空`)
    if (counts.duplicate > 0) parts.push(`${counts.duplicate} 张疑似重复待确认`)
    return parts.join('、')
  })

  const warningScopeText = computed(() => {
    const companyName = pendingRequest.value?.companyName
    return companyName ? `公司「${companyName}」` : '当前台账'
  })

  function doExport(request: ExportRequest): void {
    if (!request.docs.length) {
      ElMessage.warning(
        request.companyName
          ? `「${request.companyName}」没有可导出的单据`
          : '当前没有可导出的单据',
      )
      return
    }
    try {
      exportLedgerXlsx(request.docs, { companyName: request.companyName })
      showWarning.value = false
      pendingRequest.value = null
      ElMessage.success(
        request.companyName
          ? `已导出「${request.companyName}」的 ${request.docs.length} 张单据`
          : `已导出 ${request.docs.length} 张单据的总台账`,
      )
    } catch {
      ElMessage.error('导出失败，请稍后重试')
    }
  }

  function requestExportFor(request: ExportRequest): void {
    if (!request.docs.length) {
      ElMessage.warning(
        request.companyName
          ? `「${request.companyName}」没有可导出的单据`
          : '当前没有可导出的单据',
      )
      return
    }
    const counts = collectIssues(request.docs)
    if (counts.diff || counts.missing || counts.duplicate) {
      pendingRequest.value = request
      showWarning.value = true
      return
    }
    doExport(request)
  }

  function requestExport(): void {
    requestExportFor({ docs: activeDocuments.value.slice() })
  }

  function requestExportCompany(group: Pick<CompanyGroup, 'name' | 'docs'>): void {
    requestExportFor({ docs: group.docs.slice(), companyName: group.name })
  }

  function confirmExport(): void {
    const request = pendingRequest.value
    showWarning.value = false
    if (!request) return
    doExport(request)
  }

  function cancelExport(): void {
    showWarning.value = false
    pendingRequest.value = null
  }

  return {
    showWarning,
    warningIssueText,
    warningScopeText,
    requestExport,
    requestExportCompany,
    confirmExport,
    cancelExport,
  }
}
