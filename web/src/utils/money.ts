import type { AmountMode, DocumentCalc, LedgerDocument, LedgerItem, LineCalc } from '@/types/ledger'

const QTY_SCALE = 10_000n
const RATE_SCALE = 10_000n

export const DEFAULT_TAX_RATE = '0.06'

function roundHalfUpDiv(numerator: bigint, denominator: bigint): bigint {
  if (denominator <= 0n) return 0n
  const negative = numerator < 0n
  const abs = negative ? -numerator : numerator
  const quotient = abs / denominator
  const remainder = abs % denominator
  const rounded = remainder * 2n >= denominator ? quotient + 1n : quotient
  return negative ? -rounded : rounded
}

function parseScaled(raw: string, scale: number): bigint | null {
  const text = raw.trim().replace(/,/g, '')
  if (!text || !/^\d+(\.\d+)?$/.test(text)) return null
  const [intPart, fracPart = ''] = text.split('.')
  const base = 10n ** BigInt(scale)
  const padded = (fracPart + '0'.repeat(scale)).slice(0, scale)
  let scaled = BigInt(intPart || '0') * base + BigInt(padded || '0')
  if (fracPart.length > scale && fracPart[scale] >= '5') scaled += 1n
  return scaled
}

export function parseQtyMilli(raw: string): bigint | null {
  return parseScaled(raw, 4)
}

export function parsePriceCents(raw: string): bigint | null {
  return parseScaled(raw, 2)
}

export function parseRateScaled(raw: string): bigint | null {
  const scaled = parseScaled(raw, 4)
  if (scaled === null || scaled > RATE_SCALE) return null
  return scaled
}

export function calcLineItem(item: LedgerItem, doc: Pick<LedgerDocument, 'amountMode'>): LineCalc {
  const missingFields: string[] = []
  if (!item.name.trim()) missingFields.push('品名')

  const qtyScaled = parseQtyMilli(item.qty)
  if (qtyScaled === null || qtyScaled <= 0n) missingFields.push('数量')

  const priceCents = parsePriceCents(item.unitPrice)
  if (priceCents === null) missingFields.push('单价')

  const rateBps = parseRateScaled(item.taxRate)
  if (rateBps === null) missingFields.push('税率')

  let amountCents: bigint | null = null
  let netCents: bigint | null = null
  let taxCents: bigint | null = null
  let grossCents: bigint | null = null

  if (qtyScaled !== null && qtyScaled > 0n && priceCents !== null) {
    amountCents = roundHalfUpDiv(qtyScaled * priceCents, QTY_SCALE)
    const effectiveRate = rateBps ?? 0n
    if (doc.amountMode === 'exclusive') {
      netCents = amountCents
      taxCents = roundHalfUpDiv(amountCents * effectiveRate, RATE_SCALE)
      grossCents = netCents + taxCents
    } else {
      grossCents = amountCents
      netCents = roundHalfUpDiv(grossCents * RATE_SCALE, RATE_SCALE + effectiveRate)
      taxCents = grossCents - netCents
    }
  }

  const recognized = item.recognizedAmountCents
  const diffCents = recognized !== null && amountCents !== null ? Number(amountCents) - recognized : null

  return {
    amountCents,
    netCents,
    taxCents,
    grossCents,
    missingFields,
    diffCents,
    diffPending: diffCents !== null && diffCents !== 0 && !item.diffConfirmed,
  }
}

export function calcDocument(
  doc: Pick<
    LedgerDocument,
    'items' | 'amountMode' | 'recognizedTotalCents' | 'totalDiffConfirmed'
  >,
): DocumentCalc {
  const lines: Record<string, LineCalc> = {}
  let subtotalCents = 0
  let taxCents = 0
  let totalCents = 0
  let missingCount = 0
  let rowDiffPendingCount = 0

  for (const item of doc.items) {
    const line = calcLineItem(item, doc)
    lines[item.id] = line
    missingCount += line.missingFields.length
    if (line.diffPending) rowDiffPendingCount += 1
    if (line.netCents !== null && line.taxCents !== null && line.grossCents !== null) {
      subtotalCents += Number(line.netCents)
      taxCents += Number(line.taxCents)
      totalCents += Number(line.grossCents)
    }
  }

  const totalDiffCents =
    doc.recognizedTotalCents !== null ? totalCents - doc.recognizedTotalCents : null
  const totalDiffPending =
    totalDiffCents !== null && totalDiffCents !== 0 && !doc.totalDiffConfirmed

  return {
    lines,
    subtotalCents,
    taxCents,
    totalCents,
    missingCount,
    rowDiffPendingCount,
    totalDiffCents,
    totalDiffPending,
    issueCount: missingCount + rowDiffPendingCount + (totalDiffPending ? 1 : 0),
  }
}

export function formatMoney(cents: number): string {
  const negative = cents < 0
  const abs = Math.abs(cents)
  const yuan = Math.floor(abs / 100).toLocaleString('en-US')
  const fen = String(abs % 100).padStart(2, '0')
  return `${negative ? '-' : ''}${yuan}.${fen}`
}

export function formatYuan(cents: number): string {
  return cents < 0 ? `-¥${formatMoney(-cents)}` : `¥${formatMoney(cents)}`
}

export function formatSignedYuan(cents: number): string {
  const sign = cents > 0 ? '+' : cents < 0 ? '-' : ''
  return `${sign}¥${formatMoney(Math.abs(cents))}`
}

export function centsToNumber(cents: number): number {
  return Number((cents / 100).toFixed(2))
}

export function modeLabel(mode: AmountMode): string {
  return mode === 'exclusive' ? '不含税' : '含税'
}

export function lineStatusText(line: LineCalc): string {
  const parts: string[] = []
  if (line.missingFields.length) parts.push(`缺：${line.missingFields.join('、')}`)
  if (line.diffCents !== null && line.diffCents !== 0) {
    parts.push(line.diffPending ? `差异待确认 ${formatSignedYuan(line.diffCents)}` : '已确认差异')
  }
  return parts.length ? parts.join('；') : '正常'
}
