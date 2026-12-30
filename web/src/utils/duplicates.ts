import type { DocumentCalc, DuplicateMatch, LedgerDocument } from '@/types/ledger'
import { normalizeCompanyName } from '@/utils/companyGroups'

const ITEM_OVERLAP_THRESHOLD = 0.5

function normalizeDocNo(raw: string): string {
  return raw.replace(/\s+/g, '').toUpperCase()
}

function normalizeItemKey(raw: string): string {
  return raw.replace(/\s+/g, ' ').trim().toLowerCase()
}

function itemKeysOf(doc: LedgerDocument): string[] {
  const keys = new Set<string>()
  for (const item of doc.items) {
    const key = normalizeItemKey(item.name) || normalizeItemKey(item.spec)
    if (key) keys.add(key)
  }
  return Array.from(keys)
}

interface PairSignals {
  isDuplicate: boolean
  sameNo: boolean
  sameDate: boolean
  sameAmount: boolean
  itemOverlap: number
  reasons: string[]
}

function pairSignals(
  a: LedgerDocument,
  b: LedgerDocument,
  calcA: DocumentCalc | undefined,
  calcB: DocumentCalc | undefined,
): PairSignals | null {
  if (!calcA || !calcB) return null
  const noA = normalizeDocNo(a.docNo)
  const noB = normalizeDocNo(b.docNo)
  const sameNo = !!noA && noA === noB
  const sameDate = !!a.docDate && a.docDate === b.docDate
  const sameAmount = calcA.totalCents > 0 && calcA.totalCents === calcB.totalCents

  const keysA = itemKeysOf(a)
  const keysB = itemKeysOf(b)
  let itemOverlap = 0
  if (keysA.length && keysB.length) {
    const setB = new Set(keysB)
    const shared = keysA.filter((key) => setB.has(key)).length
    itemOverlap = shared / Math.min(keysA.length, keysB.length)
  }
  const itemMatch = itemOverlap >= ITEM_OVERLAP_THRESHOLD
  const bothNoItems = keysA.length === 0 && keysB.length === 0
  const companyA = normalizeCompanyName(a.companyName).toLowerCase()
  const companyB = normalizeCompanyName(b.companyName).toLowerCase()
  const sameCompany = !!companyA && companyA === companyB

  const isDuplicate =
    sameNo ||
    (sameDate && sameAmount && itemMatch) ||
    (sameDate && sameAmount && bothNoItems && sameCompany)

  const reasons: string[] = []
  if (sameNo) reasons.push('单号相同')
  if (sameDate) reasons.push('日期相同')
  if (sameAmount) reasons.push('金额相同')
  if (itemOverlap > 0) {
    const identicalItems = itemOverlap >= 0.999 && keysA.length === keysB.length
    reasons.push(identicalItems ? '物品相同' : `物品重合 ${Math.round(itemOverlap * 100)}%`)
  }

  return { isDuplicate, sameNo, sameDate, sameAmount, itemOverlap, reasons }
}

function buildMatch(
  other: LedgerDocument,
  calcs: Record<string, DocumentCalc>,
  signals: PairSignals,
): DuplicateMatch {
  const otherCalc = calcs[other.id]
  return {
    otherId: other.id,
    otherLabel: other.sourceLabel,
    otherNo: other.docNo,
    otherDate: other.docDate,
    otherTotalCents: otherCalc?.totalCents ?? 0,
    otherArchived: !!other.archivedAt,
    sameNo: signals.sameNo,
    sameDate: signals.sameDate,
    sameAmount: signals.sameAmount,
    itemOverlap: signals.itemOverlap,
    reasons: signals.reasons,
  }
}

function isIgnoredPair(a: LedgerDocument, b: LedgerDocument): boolean {
  return (
    (a.duplicateIgnoredWith ?? []).includes(b.id) ||
    (b.duplicateIgnoredWith ?? []).includes(a.id)
  )
}

export function findDuplicateMatches(
  docs: LedgerDocument[],
  calcs: Record<string, DocumentCalc>,
): Record<string, DuplicateMatch> {
  const matches: Record<string, DuplicateMatch> = {}
  for (let i = 0; i < docs.length; i += 1) {
    const a = docs[i]
    for (let j = i + 1; j < docs.length; j += 1) {
      const b = docs[j]
      const aArchived = !!a.archivedAt
      const bArchived = !!b.archivedAt
      if (aArchived && bArchived) continue
      if (isIgnoredPair(a, b)) continue
      const signals = pairSignals(a, b, calcs[a.id], calcs[b.id])
      if (!signals || !signals.isDuplicate) continue

      if (aArchived && !bArchived) {
        if (!matches[b.id]) matches[b.id] = buildMatch(a, calcs, signals)
      } else if (!aArchived && bArchived) {
        if (!matches[a.id]) matches[a.id] = buildMatch(b, calcs, signals)
      } else if (!matches[b.id]) {
        matches[b.id] = buildMatch(a, calcs, signals)
      }
    }
  }
  return matches
}
