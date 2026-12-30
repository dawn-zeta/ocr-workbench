import type { AmountMode, LedgerDocument, LedgerItem } from '@/types/ledger'
import { DEFAULT_TAX_RATE } from '@/utils/money'
import { createId } from '@/utils/id'

export interface OcrTablePayload {
  cells: string[][]
}

export interface OcrTaskResultPayload {
  markdown: string
  tables: OcrTablePayload[]
  raw_text?: string
  engine_name?: string
}

export interface BuildDocumentParams {
  result: OcrTaskResultPayload
  file: File
  batchId: string
  sourceLabel: string
}

type ColumnField = 'name' | 'spec' | 'unit' | 'qty' | 'unitPrice' | 'amount' | 'taxRate' | 'remark'

type ColumnMap = Partial<Record<ColumnField, number>>

interface HeaderMatch {
  map: ColumnMap
  mode: AmountMode
  score: number
  cells: string[]
}

interface ParsedRowDraft {
  name: string
  spec: string
  unit: string
  qty: string
  unitPrice: string
  taxRate: string | null
  remark: string
  recognizedAmountCents: number | null
}

interface SummaryCandidate {
  kind: 'priceTotal' | 'total'
  cents: number
}

const BUYER_LABELS = [
  '购买方名称',
  '购方名称',
  '购货单位名称',
  '客户名称',
  '收货单位',
  '单位名称',
  '购买方',
  '购货单位',
  '买方',
  '甲方',
  '客户',
  '购方',
].sort((a, b) => b.length - a.length)

const DOC_NO_LABELS = [
  '发票号码',
  '票据号码',
  '单据编号',
  '订单编号',
  '收据号码',
  '收据号',
  '凭证号',
  '单据号',
  '订单号',
  '票号',
  '单号',
].sort((a, b) => b.length - a.length)

const DATE_LABELS = ['开票日期', '单据日期', '填开日期', '交易日期', '日期'].sort(
  (a, b) => b.length - a.length,
)

const BUYER_HEADER_RE = /^(?:购买方|购方|购货单位|客户|买方|甲方)(?:信息|名称)?$/
const DOC_NO_HEADER_RE = /^(?:发票号码|票据号码|单据编号|单据号|订单编号|订单号|单号|凭证号|收据号|票号)$/
const DATE_HEADER_RE = /^(?:开票日期|单据日期|填开日期|交易日期|日期)$/
const SUMMARY_ROW_RE =
  /^(?:合计|总计|小计|价税合计|金额合计|税额合计|大写|小写|合计金额|总金额|应付金额|实付金额|支付金额|应收金额|备注|开票人|收款人|复核人|销售方|购买方|销售方信息|购买方信息|地址|电话|开户行|开户银行|账号)/

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function normalizeCell(value: unknown): string {
  if (typeof value !== 'string') return ''
  return value.replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim()
}

function collectUnits(markdown: string, tables: OcrTablePayload[]): string[] {
  const units: string[] = []
  for (const line of markdown.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (trimmed) units.push(trimmed)
  }
  for (const table of tables) {
    for (const row of table.cells ?? []) {
      const cells = (row ?? []).map(normalizeCell).filter(Boolean)
      if (!cells.length) continue
      units.push(cells.join(' | '))
      units.push(...cells)
    }
  }
  return units
}

function cleanLabelValue(raw: string): string {
  let value = raw.replace(/^[\s:：]+/, '').trim()
  const labelAlt = [
    ...DOC_NO_LABELS,
    ...DATE_LABELS,
    '纳税人识别号',
    '统一社会信用代码',
    '地址电话',
    '地址',
    '联系电话',
    '手机号码',
    '手机号',
    '开户行及账号',
    '开户行',
    '开户银行',
    '账号',
    '销售方',
    '购买方',
    '备注',
    '开票人',
    '收款人',
    '复核人',
    '密码区',
    '电话',
    '手机',
    '传真',
  ]
    .sort((a, b) => b.length - a.length)
    .map(escapeRegExp)
    .join('|')
  const stop = new RegExp(`(?:${labelAlt})`).exec(value)
  if (stop && stop.index > 0) value = value.slice(0, stop.index)
  value = value.trim()
  value = value.replace(
    /(?:\s+|(?<=[\u4e00-\u9fffA-Za-z]))(?:\+?86[-\s]?)?1[3-9]\d{9}$/,
    '',
  )
  value = value.replace(/\s+\d{6,}$/, '')
  return value.replace(/[\s,，;；。|｜]+$/g, '').trim()
}

function isValidCustomerName(value: string): boolean {
  if (value.length < 2 || value.length > 50) return false
  if (/^\d+$/.test(value)) return false
  if (/(?:识别号|税号|电话|开户行|账号)/.test(value)) return false
  return true
}

function cleanCustomerCandidate(raw: string): string {
  const value = cleanLabelValue(raw).replace(/^(?:名称|信息)\s*[:：]?\s*/, '').trim()
  const compact = value.replace(/\s+/g, '')
  if (
    /^(?:购买方|购方|购货单位|客户|买方|甲方|销售方|销方|销货单位|卖方|乙方)(?:信息|名称)?$/.test(
      compact,
    )
  ) {
    return ''
  }
  return isValidCustomerName(value) ? value : ''
}

function extractBuyerFromUnits(units: string[]): string {
  const labelAlt = BUYER_LABELS.map(escapeRegExp).join('|')
  const pattern = new RegExp(
    `(?:^|[\\s,，;；|｜])(?:${labelAlt})\\s*(?:信息)?\\s*(?:名称)?\\s*[:：]\\s*([^\\n|｜]{1,80})`,
  )
  for (const unit of units) {
    const match = pattern.exec(unit)
    if (!match) continue
    const value = cleanCustomerCandidate(match[1] ?? '')
    if (value) return value
  }
  return ''
}

function parseBuyerCell(cell: string): string {
  const labeled = /^(?:名称|客户名称|购买方名称|购方名称)\s*[:：]\s*(.+)$/.exec(cell)
  if (labeled) {
    const value = cleanCustomerCandidate(labeled[1] ?? '')
    if (value) return value
  }
  return cleanCustomerCandidate(cell)
}

function extractBuyerFromTables(tables: OcrTablePayload[]): string {
  for (const table of tables) {
    const rows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    for (let r = 0; r < rows.length; r += 1) {
      const row = rows[r] ?? []
      for (let c = 0; c < row.length; c += 1) {
        const cell = (row[c] ?? '').replace(/\s+/g, '')
        if (!BUYER_HEADER_RE.test(cell)) continue

        for (let j = c + 1; j < Math.min(row.length, c + 4); j += 1) {
          const candidate = row[j] ?? ''
          if (!candidate) continue
          const compact = candidate.replace(/\s+/g, '')
          if (compact === '名称' || compact === '客户名称' || compact === '购买方名称') continue
          const value = parseBuyerCell(candidate)
          if (value) return value
          if (/[:：]/.test(candidate)) break
          break
        }

        const nextRow = rows[r + 1]
        if (nextRow) {
          for (let j = c; j < Math.min(nextRow.length, c + 3); j += 1) {
            const candidate = nextRow[j] ?? ''
            if (!candidate) continue
            const value = parseBuyerCell(candidate)
            if (value) return value
            if (/[:：]/.test(candidate)) break
            break
          }
        }
      }
    }
  }
  return ''
}

const SELLER_LABELS = [
  '销售方名称',
  '销方名称',
  '销货单位名称',
  '销售方',
  '销方',
  '销货单位',
  '卖方',
  '公司名称',
].sort((a, b) => b.length - a.length)

const SELLER_HEADER_RE = /^(?:销售方|销方|销货单位|卖方|公司名称)(?:名称)?$/
const COMPANY_SUFFIX =
  '(?:有限责任公司|股份有限公司|有限公司|公司|集团|厂|商行|商贸|经营部|商店|店|中心|工作室|合作社|事务所|医院|学校|银行|酒店|超市)'
const COMPANY_LINE_RE = new RegExp(
  `^([\\u4e00-\\u9fffA-Za-z0-9（）()·\\-\\s]{2,40}?${COMPANY_SUFFIX})(?=$|[\\s|｜,，;；:：]|销售单|送货单|收据|发票|出库单|入库单)`,
)

function cleanCompanyCandidate(raw: string): string {
  const text = raw.replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim()
  if (!text) return ''
  if (/(?:识别号|税号|电话|开户行|账号|日期|单据编号|单号)/.test(text)) return ''
  const match = COMPANY_LINE_RE.exec(text)
  if (!match) return ''
  const value = (match[1] ?? '').trim()
  if (value.length < 2 || value.length > 50) return ''
  if (/示例单据|仅供系统演示/.test(value)) return ''
  return value
}

const BUYER_LINE_RE = new RegExp(
  `^(?:#+\\s*)?(?:${BUYER_LABELS.map(escapeRegExp).join('|')})(?:信息|名称)?\\s*[:：]?`,
)

function extractCompanyFromMarkdown(markdown: string): string {
  const lines = markdown
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
  if (!lines.length) return ''

  const sellerLabelAlt = SELLER_LABELS.map(escapeRegExp).join('|')
  const sellerPattern = new RegExp(
    `(?:^|[\\s,，;；|｜])(?:${sellerLabelAlt})\\s*(?:名称)?\\s*[:：]\\s*([^\\n|｜]{1,80})`,
  )
  for (const line of lines) {
    if (line.startsWith('|') || line.startsWith('<')) continue
    const cleaned = line.replace(/^#+\s*/, '').replace(/\*\*/g, '').trim()
    const seller = sellerPattern.exec(cleaned)
    if (!seller) continue
    const value = cleanCompanyCandidate(seller[1] ?? '')
    if (value) return value
  }

  let inspected = 0
  for (const line of lines) {
    if (line.startsWith('|') || line.startsWith('<')) continue
    inspected += 1
    if (inspected > 8) break
    const cleaned = line.replace(/^#+\s*/, '').replace(/\*\*/g, '').trim()
    if (!cleaned || BUYER_LINE_RE.test(cleaned)) continue
    const value = cleanCompanyCandidate(cleaned)
    if (value) return value
  }
  return ''
}

function parseCompanyCell(cell: string): string {
  const labeled = /^(?:名称|公司名称|销售方名称|销方名称|销货单位名称)\s*[:：]\s*(.+)$/.exec(
    cell.trim(),
  )
  if (labeled) {
    const value = cleanCompanyCandidate(labeled[1] ?? '')
    if (value) return value
  }
  return cleanCompanyCandidate(cell)
}

function extractCompanyFromTables(tables: OcrTablePayload[]): string {
  for (const table of tables) {
    const rows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    for (let r = 0; r < rows.length; r += 1) {
      const row = rows[r] ?? []
      for (let c = 0; c < row.length; c += 1) {
        const compact = (row[c] ?? '').replace(/\s+/g, '')
        if (!SELLER_HEADER_RE.test(compact)) continue
        for (let j = c + 1; j < Math.min(row.length, c + 4); j += 1) {
          const candidate = row[j] ?? ''
          if (!candidate) continue
          if (SELLER_HEADER_RE.test(candidate.replace(/\s+/g, ''))) continue
          const value = parseCompanyCell(candidate)
          if (value) return value
          break
        }
        const nextRow = rows[r + 1]
        if (nextRow) {
          for (let j = c; j < Math.min(nextRow.length, c + 3); j += 1) {
            const candidate = nextRow[j] ?? ''
            if (!candidate) continue
            const value = parseCompanyCell(candidate)
            if (value) return value
            break
          }
        }
      }
    }
  }

  for (const table of tables) {
    const rows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    for (let r = 0; r < Math.min(rows.length, 2); r += 1) {
      const row = rows[r] ?? []
      if (
        row.some((cell) => {
          const compact = cell.replace(/\s+/g, '')
          return BUYER_HEADER_RE.test(compact) || BUYER_LINE_RE.test(cell)
        })
      ) {
        continue
      }
      for (const cell of row) {
        if (!cell) continue
        if (BUYER_LINE_RE.test(cell)) continue
        const value = parseCompanyCell(cell)
        if (value) return value
      }
    }
  }
  return ''
}

function matchDocNoText(text: string): string {
  const cleaned = text.replace(/\s+/g, ' ').trim()
  if (!cleaned) return ''
  const labelAlt = DOC_NO_LABELS.map(escapeRegExp).join('|')
  const labeled = new RegExp(
    `(?:${labelAlt})\\s*[:：]?\\s*(?:No\\.?|NO\\.?|№)?\\s*([A-Za-z0-9][A-Za-z0-9\\-_/]{2,30})`,
    'i',
  ).exec(cleaned)
  if (labeled) {
    const value = labeled[1] ?? ''
    if (/\d/.test(value)) return value
  }
  const direct = /^(?:No\.?|NO\.?|№)?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,30})$/i.exec(cleaned)
  if (direct) {
    const value = direct[1] ?? ''
    if (/\d/.test(value) && !/^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$/.test(value)) return value
  }
  return ''
}

function extractDocNoFromUnits(units: string[]): string {
  const labelAlt = DOC_NO_LABELS.map(escapeRegExp).join('|')
  const pattern = new RegExp(
    `(?:^|[\\s,，;；|｜])(?:${labelAlt})\\s*(?:号码|编号|号)?\\s*[:：]?\\s*(?:No\\.?|NO\\.?|№)?\\s*([A-Za-z0-9][A-Za-z0-9\\-_/]{2,30})`,
    'i',
  )
  for (const unit of units) {
    const match = pattern.exec(unit)
    if (!match) continue
    const value = match[1] ?? ''
    if (/\d/.test(value)) return value
  }
  return ''
}

function extractDocNoFromTables(tables: OcrTablePayload[]): string {
  for (const table of tables) {
    const rows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    for (let r = 0; r < rows.length; r += 1) {
      const row = rows[r] ?? []
      for (let c = 0; c < row.length; c += 1) {
        const compact = (row[c] ?? '').replace(/[\s:：]/g, '')
        if (!DOC_NO_HEADER_RE.test(compact)) continue
        for (let j = c + 1; j < Math.min(row.length, c + 3); j += 1) {
          const candidate = row[j] ?? ''
          if (!candidate) continue
          const value = matchDocNoText(candidate)
          if (value) return value
          break
        }
        const next = rows[r + 1]?.[c] ?? ''
        if (next) {
          const value = matchDocNoText(next)
          if (value) return value
        }
      }
    }
  }
  return ''
}

function isValidDateParts(year: number, month: number, day: number): boolean {
  if (year < 1900 || year > 2100) return false
  if (month < 1 || month > 12 || day < 1 || day > 31) return false
  const date = new Date(Date.UTC(year, month - 1, day))
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  )
}

function formatDateParts(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function parseFirstDate(text: string, allowCompact: boolean): string {
  const separated = /(\d{4})\s*(?:年|[-/.])\s*(\d{1,2})\s*(?:月|[-/.])\s*(\d{1,2})\s*日?/.exec(
    text,
  )
  if (separated) {
    const year = Number(separated[1])
    const month = Number(separated[2])
    const day = Number(separated[3])
    if (isValidDateParts(year, month, day)) return formatDateParts(year, month, day)
  }
  if (allowCompact) {
    const compact = /(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)/.exec(text)
    if (compact) {
      const year = Number(compact[1])
      const month = Number(compact[2])
      const day = Number(compact[3])
      if (isValidDateParts(year, month, day)) return formatDateParts(year, month, day)
    }
  }
  return ''
}

function extractDateFromUnits(units: string[]): string {
  const labelAlt = DATE_LABELS.map(escapeRegExp).join('|')
  const pattern = new RegExp(
    `(?:^|[\\s,，;；|｜])(?:${labelAlt})\\s*(?:[:：]|\\s)\\s*([^\\n|｜]{1,30})`,
  )
  for (const unit of units) {
    const match = pattern.exec(unit)
    if (!match) continue
    const value = parseFirstDate(match[1] ?? '', true)
    if (value) return value
  }
  return ''
}

function extractDateFromTables(tables: OcrTablePayload[]): string {
  for (const table of tables) {
    const rows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    for (let r = 0; r < rows.length; r += 1) {
      const row = rows[r] ?? []
      for (let c = 0; c < row.length; c += 1) {
        const cell = row[c] ?? ''
        const compact = cell.replace(/[\s:：]/g, '')
        if (!DATE_HEADER_RE.test(compact)) continue
        const inline = parseFirstDate(cell.replace(DATE_HEADER_RE, ''), true)
        if (inline) return inline
        for (let j = c + 1; j < Math.min(row.length, c + 3); j += 1) {
          const candidate = row[j] ?? ''
          if (!candidate) continue
          const value = parseFirstDate(candidate, true)
          if (value) return value
          break
        }
        const next = rows[r + 1]?.[c] ?? ''
        if (next) {
          const value = parseFirstDate(next, true)
          if (value) return value
        }
      }
    }
  }
  return ''
}

function extractFallbackDate(units: string[]): string {
  for (const unit of units) {
    const value = parseFirstDate(unit, false)
    if (value) return value
  }
  return ''
}

function normalizeDecimalString(raw: string): string {
  const [rawInt = '0', rawFrac = ''] = raw.split('.')
  const intPart = rawInt.replace(/^0+(?=\d)/, '') || '0'
  const fracPart = rawFrac.replace(/0+$/, '')
  return fracPart ? `${intPart}.${fracPart}` : intPart
}

function divideDecimalBy100(raw: string): string {
  const normalized = normalizeDecimalString(raw)
  const [intPart = '0', fracPart = ''] = normalized.split('.')
  const digits = intPart + fracPart
  const position = intPart.length - 2
  let result: string
  if (position <= 0) {
    result = `0.${'0'.repeat(-position)}${digits}`
  } else {
    const left = digits.slice(0, position)
    const right = digits.slice(position)
    result = right ? `${left}.${right}` : left
  }
  return normalizeDecimalString(result)
}

function normalizeTaxRate(raw: string): string | null {
  const text = raw.replace(/\u00a0/g, ' ').replace(/\s+/g, '').replace(/％/g, '%')
  if (!text) return null
  if (/^(?:免税|不征税|零税率)/.test(text)) return '0'
  if (/^[*＊]+$/.test(text)) return '0'
  const match = /(\d+(?:\.\d+)?|\.\d+)\s*(%)?/.exec(text)
  if (!match) return null
  const numberText = (match[1] ?? '').startsWith('.') ? `0${match[1]}` : (match[1] ?? '')
  const isPercent = Boolean(match[2]) || text.includes('%') || Number(numberText) > 1
  const decimal = isPercent ? divideDecimalBy100(numberText) : normalizeDecimalString(numberText)
  const numeric = Number(decimal)
  if (!Number.isFinite(numeric) || numeric < 0 || numeric > 1) return null
  return decimal
}

function decimalTokenToCents(token: string): number | null {
  const negative = token.startsWith('-')
  const body = negative ? token.slice(1) : token
  if (!/^\d+(?:\.\d+)?$/.test(body)) return null
  const [intPart = '0', fracPart = ''] = body.split('.')
  const padded = `${fracPart}00`.slice(0, 2)
  let cents = BigInt(intPart || '0') * 100n + BigInt(padded)
  if (fracPart.length > 2 && fracPart[2] >= '5') cents += 1n
  const value = Number(cents)
  return negative ? -value : value
}

function parseAmountCents(raw: string): number | null {
  if (!raw) return null
  let text = raw.replace(/\u00a0/g, ' ').trim()
  if (!text || /%/.test(text)) return null
  text = text.replace(/[¥￥$]/g, '').replace(/[,，\s]/g, '')
  const match = /-?\d+(?:\.\d+)?/.exec(text)
  if (!match) return null
  return decimalTokenToCents(match[0])
}

function formatCentsPlain(cents: number): string {
  const negative = cents < 0
  const abs = Math.abs(cents)
  const yuan = Math.floor(abs / 100)
  const fen = String(abs % 100).padStart(2, '0')
  return `${negative ? '-' : ''}${yuan}.${fen}`
}

function parsePriceField(raw: string): string {
  if (!raw) return ''
  const text = raw.replace(/[¥￥$]/g, '').replace(/[,，\s]/g, '')
  const match = /\d+(?:\.\d+)?/.exec(text)
  if (!match) return ''
  const cents = decimalTokenToCents(match[0])
  return cents === null || cents < 0 ? '' : formatCentsPlain(cents)
}

function parseQtyField(raw: string): string {
  if (!raw) return ''
  const text = raw.replace(/[,，\s]/g, '')
  const match = /\d+(?:\.\d+)?/.exec(text)
  if (!match) return ''
  return normalizeDecimalString(match[0])
}

function isNumericLikeCell(cell: string): boolean {
  const text = cell.replace(/\s+/g, '')
  if (!text) return false
  return /^[-+]?[¥￥$]?\d[\d,]*(?:\.\d+)?%?$/.test(text)
}

function matchHeaderField(rawCell: string): ColumnField | null {
  const cell = rawCell.replace(/\s+/g, '')
  if (!cell) return null
  if (/备注/.test(cell)) return 'remark'
  if (/税率|征收率/.test(cell)) return 'taxRate'
  if (/税额/.test(cell) && !/价税合计/.test(cell)) return null
  if (/单价/.test(cell)) return 'unitPrice'
  if (/数量/.test(cell)) return 'qty'
  if (
    /^(?:计量)?单位$/.test(cell) ||
    (cell.includes('单位') && !cell.includes('单价') && !cell.includes('名称'))
  ) {
    return 'unit'
  }
  if (/品名|名称|全名|货物|服务名称|商品名称|项目名称/.test(cell)) return 'name'
  if (/规格|型号/.test(cell)) return 'spec'
  if (/价税合计/.test(cell)) return 'amount'
  if (/金额/.test(cell)) return 'amount'
  if (/^(?:小计|合计)$/.test(cell)) return 'amount'
  if (/^(?:商品|项目)$/.test(cell)) return 'name'
  return null
}

function isInclusiveCell(cell: string): boolean {
  return cell.includes('含税') && !cell.includes('不含税')
}

function detectAmountMode(headerCells: string[]): AmountMode {
  let hasInclusive = false
  let hasExclusive = false
  for (const cell of headerCells) {
    if (cell.includes('不含税')) hasExclusive = true
    else if (cell.includes('含税') || cell.includes('价税合计')) hasInclusive = true
  }
  return hasInclusive && !hasExclusive ? 'inclusive' : 'exclusive'
}

function scoreAmountHeader(cell: string, mode: AmountMode): number {
  const compact = cell.replace(/\s+/g, '')
  if (/价税合计/.test(compact)) return 0
  if (compact === '金额') return 1
  if (/^(?:小计|合计)$/.test(compact)) return 3
  if (mode === 'inclusive' && isInclusiveCell(compact)) return 1
  if (mode === 'exclusive' && !isInclusiveCell(compact)) return 1
  return 2
}

function scorePriceHeader(cell: string, mode: AmountMode): number {
  const compact = cell.replace(/\s+/g, '')
  if (compact === '单价') return 0
  if (mode === 'inclusive') return isInclusiveCell(compact) ? 1 : 2
  return isInclusiveCell(compact) ? 2 : 1
}

function buildColumnMap(cells: string[]): { map: ColumnMap; mode: AmountMode } {
  const mode = detectAmountMode(cells)
  const candidates: Array<{ field: ColumnField; index: number; cell: string }> = []
  cells.forEach((rawCell, index) => {
    const cell = rawCell.replace(/\s+/g, '')
    const field = matchHeaderField(cell)
    if (field) candidates.push({ field, index, cell })
  })

  function pick(field: ColumnField, scorer?: (cell: string) => number): number | undefined {
    let best: { index: number; score: number } | null = null
    for (const candidate of candidates) {
      if (candidate.field !== field) continue
      const score = scorer ? scorer(candidate.cell) : 0
      if (!best || score < best.score) best = { index: candidate.index, score }
    }
    return best?.index
  }

  const map: ColumnMap = {
    name: pick('name'),
    spec: pick('spec'),
    unit: pick('unit'),
    qty: pick('qty'),
    unitPrice: pick('unitPrice', (cell) => scorePriceHeader(cell, mode)),
    amount: pick('amount', (cell) => scoreAmountHeader(cell, mode)),
    taxRate: pick('taxRate'),
    remark: pick('remark'),
  }
  return { map, mode }
}

function detectHeaderRow(cells: string[]): HeaderMatch | null {
  const nonEmpty = cells.filter(Boolean)
  if (nonEmpty.length < 2) return null

  const { map, mode } = buildColumnMap(cells)
  if (map.name === undefined) return null
  if (map.amount === undefined && map.unitPrice === undefined && map.qty === undefined) return null

  const numericFields: ColumnField[] = ['qty', 'unitPrice', 'amount', 'taxRate']
  for (const field of numericFields) {
    const index = map[field]
    if (index === undefined) continue
    const cell = cells[index] ?? ''
    if (!cell || isNumericLikeCell(cell)) return null
  }
  const nameCell = cells[map.name] ?? ''
  if (!nameCell || nameCell.length > 24 || isNumericLikeCell(nameCell)) return null

  let score = 0
  if (map.name !== undefined) score += 4
  if (map.amount !== undefined) score += 4
  if (map.unitPrice !== undefined) score += 2
  if (map.qty !== undefined) score += 2
  if (map.taxRate !== undefined) score += 1
  if (map.spec !== undefined) score += 1
  if (map.unit !== undefined) score += 1
  if (map.remark !== undefined) score += 1
  return { map, mode, score, cells }
}

function cellAt(cells: string[], index: number | undefined): string {
  if (index === undefined) return ''
  return cells[index] ?? ''
}

function isSummaryRow(cells: string[]): boolean {
  const nonEmpty = cells.filter(Boolean)
  if (!nonEmpty.length) return true
  const first = (nonEmpty[0] ?? '').replace(/\s+/g, '')
  if (SUMMARY_ROW_RE.test(first)) return true
  const joined = nonEmpty.join('')
  return /价税合计/.test(joined)
}

function summaryLabelType(cell: string): 'priceTotal' | 'total' | null {
  const compact = cell.replace(/\s+/g, '')
  if (!compact) return null
  if (/价税合计/.test(compact)) return 'priceTotal'
  if (
    /^(?:合计|总计|小计|合计金额|金额合计|总金额|应付金额|实付金额|支付金额|应收金额)(?:[（(].*[)）])?[:：]?$/.test(
      compact,
    ) ||
    /^[（(]?小写[)）]?[:：]?/.test(compact)
  ) {
    return 'total'
  }
  return null
}

function extractSummaryCandidate(
  cells: string[],
  activeHeader: HeaderMatch | null,
): SummaryCandidate | null {
  for (let index = 0; index < cells.length; index += 1) {
    const cell = cells[index] ?? ''
    if (!cell) continue
    const kind = summaryLabelType(cell)
    if (!kind) continue

    const sameCell = parseAmountCents(cell)
    if (sameCell !== null && /\d/.test(cell)) {
      return { kind, cents: sameCell }
    }

    if (kind === 'total' && activeHeader?.map.amount !== undefined) {
      const amountIndex = activeHeader.map.amount
      if (amountIndex !== index) {
        const mapped = parseAmountCents(cells[amountIndex] ?? '')
        if (mapped !== null) return { kind, cents: mapped }
      }
    }

    for (let j = cells.length - 1; j > index; j -= 1) {
      const candidate = cells[j] ?? ''
      if (!candidate || /%/.test(candidate)) continue
      const cents = parseAmountCents(candidate)
      if (cents !== null) return { kind, cents }
    }

    for (let j = cells.length - 1; j >= 0; j -= 1) {
      if (j === index) continue
      const candidate = cells[j] ?? ''
      if (!candidate || /%/.test(candidate)) continue
      const cents = parseAmountCents(candidate)
      if (cents !== null) return { kind, cents }
    }
  }
  return null
}

function parseDataRow(cells: string[], map: ColumnMap): ParsedRowDraft | null {
  const name = cellAt(cells, map.name)
  if (!name) return null

  const spec = cellAt(cells, map.spec)
  const unit = cellAt(cells, map.unit)
  const remark = cellAt(cells, map.remark)
  const qtyHeaderPresent = map.qty !== undefined
  const qtyCell = cellAt(cells, map.qty)
  const priceCell = cellAt(cells, map.unitPrice)
  const amountCell = cellAt(cells, map.amount)
  const taxCell = cellAt(cells, map.taxRate)

  if (
    !qtyCell &&
    !priceCell &&
    !amountCell &&
    !taxCell &&
    !spec &&
    !unit &&
    !remark
  ) {
    return null
  }

  let qty = qtyHeaderPresent ? parseQtyField(qtyCell) : '1'
  let unitPrice = parsePriceField(priceCell)
  const recognizedAmountCents = map.amount !== undefined ? parseAmountCents(amountCell) : null

  if (!qtyHeaderPresent) {
    qty = '1'
    if (!unitPrice && recognizedAmountCents !== null && recognizedAmountCents >= 0) {
      unitPrice = formatCentsPlain(recognizedAmountCents)
    }
  } else if (!unitPrice && recognizedAmountCents !== null && recognizedAmountCents >= 0) {
    const qtyValue = Number(qty)
    if (Number.isFinite(qtyValue) && qtyValue > 0) {
      unitPrice = formatCentsPlain(Math.round(recognizedAmountCents / qtyValue))
    }
  }

  return {
    name,
    spec,
    unit,
    qty,
    unitPrice,
    taxRate: taxCell ? normalizeTaxRate(taxCell) : null,
    remark,
    recognizedAmountCents,
  }
}

function tablesToMarkdown(tables: OcrTablePayload[]): string {
  const blocks: string[] = []
  for (const table of tables) {
    const rows = (table.cells ?? [])
      .map((row) => (row ?? []).map((cell) => normalizeCell(cell).replace(/\|/g, '\\|')))
      .filter((row) => row.some(Boolean))
    if (!rows.length) continue
    const width = Math.max(...rows.map((row) => row.length))
    const padded = rows.map((row) =>
      Array.from({ length: width }, (_, index) => row[index] ?? ''),
    )
    const lines = [
      `| ${padded[0]?.join(' | ') ?? ''} |`,
      `| ${Array.from({ length: width }, () => '---').join(' | ')} |`,
      ...padded.slice(1).map((row) => `| ${row.join(' | ')} |`),
    ]
    blocks.push(lines.join('\n'))
  }
  return blocks.join('\n\n')
}

function extractTotalFromMarkdown(markdown: string): number | null {
  if (!markdown.trim()) return null
  const patterns = [
    /价税合计\s*[（(]?\s*小写\s*[)）]?\s*[:：]?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)/,
    /[（(]\s*小写\s*[)）]\s*[:：]?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)/,
    /价税合计\s*[:：]?\s*[¥￥]\s*(\d[\d,]*(?:\.\d+)?)/,
    /价税合计\s*[:：]\s*(\d[\d,]*(?:\.\d+)?)/,
    /(?:应付金额|实付金额|支付金额|应收金额|总金额|合计金额|金额合计|总计)\s*[:：]?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)/,
    /(?:^|\n|\|)\s*合计\s*[:：]?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)/,
  ]
  for (const pattern of patterns) {
    const match = pattern.exec(markdown)
    if (!match) continue
    const cents = parseAmountCents(match[1] ?? '')
    if (cents !== null) return cents
  }
  return null
}

export function buildLedgerDocumentFromOcr(params: BuildDocumentParams): LedgerDocument {
  const { result, file, batchId, sourceLabel } = params
  const tables: OcrTablePayload[] = (result.tables ?? []).map((table) => ({
    cells: (table.cells ?? []).map((row) => (row ?? []).map((cell) => String(cell ?? ''))),
  }))
  const markdown = result.markdown ?? ''
  const units = collectUnits(markdown, tables)

  const rows: ParsedRowDraft[] = []
  let bestHeader: HeaderMatch | null = null
  let bestPriceTotal: SummaryCandidate | null = null
  let bestTotal: SummaryCandidate | null = null

  for (const table of tables) {
    const normalizedRows = (table.cells ?? []).map((row) => (row ?? []).map(normalizeCell))
    let activeHeader: HeaderMatch | null = null
    for (const cells of normalizedRows) {
      if (!cells.some(Boolean)) continue

      const summary = extractSummaryCandidate(cells, activeHeader)
      if (summary) {
        if (summary.kind === 'priceTotal') bestPriceTotal = summary
        else bestTotal = summary
        continue
      }

      const header = detectHeaderRow(cells)
      if (header) {
        activeHeader = header
        if (!bestHeader || header.score > bestHeader.score) bestHeader = header
        continue
      }

      if (isSummaryRow(cells)) continue
      if (!activeHeader) continue
      const parsed = parseDataRow(cells, activeHeader.map)
      if (parsed) rows.push(parsed)
    }
  }

  const firstTaxRate = rows.find((row) => row.taxRate !== null)?.taxRate ?? null
  const defaultTaxRate = firstTaxRate ?? DEFAULT_TAX_RATE
  const amountMode: AmountMode = bestHeader?.mode ?? 'exclusive'

  const items: LedgerItem[] = rows.map((row) => ({
    id: createId('item'),
    name: row.name,
    spec: row.spec,
    unit: row.unit,
    qty: row.qty,
    unitPrice: row.unitPrice,
    taxRate: row.taxRate ?? defaultTaxRate,
    remark: row.remark,
    recognizedAmountCents: row.recognizedAmountCents,
    diffConfirmed: false,
  }))

  const customerName = extractBuyerFromUnits(units) || extractBuyerFromTables(tables)
  const companyName =
    extractCompanyFromMarkdown(markdown) ||
    extractCompanyFromTables(tables) ||
    customerName
  const docNo = extractDocNoFromUnits(units) || extractDocNoFromTables(tables)
  const docDate =
    extractDateFromUnits(units) || extractDateFromTables(tables) || extractFallbackDate(units)

  const markdownTotal = extractTotalFromMarkdown(markdown.trim() ? markdown : tablesToMarkdown(tables))
  const recognizedTotalCents =
    bestPriceTotal?.cents ?? bestTotal?.cents ?? markdownTotal ?? null

  const rawText = (result.raw_text ?? '').trim()
  const rawOutput =
    rawText || markdown.trim() || tablesToMarkdown(tables) || '（识别接口未返回文本或表格内容）'
  const rawEngineName = (result.engine_name ?? '').trim()

  return {
    id: createId('doc'),
    batchId,
    filename: file.name || '图片',
    sourceLabel,
    imageUrl: '',
    companyName,
    customerName,
    docNo,
    docDate,
    defaultTaxRate,
    formulaId: 'standard',
    amountMode,
    status: 'pending',
    recognizedTotalCents,
    totalDiffConfirmed: false,
    rawOutput,
    rawEngineName,
    items,
  }
}
