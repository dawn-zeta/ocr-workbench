import * as XLSX from 'xlsx'
import type { DocumentCalc, LedgerDocument } from '@/types/ledger'
import { groupDocumentsByCompany } from '@/utils/companyGroups'
import {
  calcDocument,
  centsToNumber,
  formatMoney,
  formatSignedYuan,
  formatYuan,
  lineStatusText,
  modeLabel,
} from '@/utils/money'

function numericText(raw: string): number | string {
  const value = Number(raw.replace(/,/g, ''))
  return raw.trim() !== '' && Number.isFinite(value) ? value : ''
}

function docSummaryStatus(doc: LedgerDocument, calc: DocumentCalc): string {
  const parts: string[] = []
  if (calc.totalDiffPending && calc.totalDiffCents !== null) {
    parts.push(`合计差异待确认 ${formatSignedYuan(calc.totalDiffCents)}`)
  } else if (calc.totalDiffCents !== null && calc.totalDiffCents !== 0) {
    parts.push('已确认合计差异')
  }
  if (!parts.length) parts.push(calc.issueCount ? '见明细校验' : '校验通过')
  parts.push(doc.status === 'calculated' ? '已保存核算' : '草稿')
  return parts.join('；')
}

function sanitizeFilePart(raw: string): string {
  const cleaned = raw
    .replace(/[\\/:*?"<>|\r\n]+/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
  return cleaned || '未命名公司'
}

function sanitizeSheetName(raw: string): string {
  const cleaned = raw
    .replace(/[\\/:*?\[\]]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return (cleaned || '公司台账').slice(0, 31)
}

function exportFileName(companyName?: string): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(
    now.getHours(),
  )}${pad(now.getMinutes())}`
  if (companyName) return `OCR总台账_${sanitizeFilePart(companyName)}_${stamp}.xlsx`
  return `OCR总台账_${stamp}.xlsx`
}

export interface LedgerExportOptions {
  companyName?: string
}

export function exportLedgerXlsx(docs: LedgerDocument[], options: LedgerExportOptions = {}): void {
  const companyName = options.companyName
  const rows: Array<Array<string | number>> = []
  rows.push([
    '来源图片',
    '公司名称',
    '客户名称',
    '单据日期',
    '单据编号',
    '品名',
    '规格',
    '单位',
    '数量',
    '单价',
    '金额',
    '税率（小数）',
    '备注',
    '校验状态',
  ])

  const groups = groupDocumentsByCompany(docs)
  let grandSubtotal = 0
  let grandTax = 0
  let grandTotal = 0

  for (const group of groups) {
    let companySubtotal = 0
    let companyTax = 0
    let companyTotal = 0

    for (const doc of group.docs) {
      const calc = calcDocument(doc)
      grandSubtotal += calc.subtotalCents
      grandTax += calc.taxCents
      grandTotal += calc.totalCents
      companySubtotal += calc.subtotalCents
      companyTax += calc.taxCents
      companyTotal += calc.totalCents

      if (doc.items.length) {
        doc.items.forEach((item, index) => {
          const line = calc.lines[item.id]
          rows.push([
            index === 0 ? doc.sourceLabel : '',
            index === 0 ? doc.companyName : '',
            index === 0 ? doc.customerName : '',
            index === 0 ? doc.docDate : '',
            index === 0 ? doc.docNo : '',
            item.name,
            item.spec,
            item.unit,
            numericText(item.qty),
            numericText(item.unitPrice),
            line && line.amountCents !== null ? centsToNumber(Number(line.amountCents)) : '',
            numericText(item.taxRate),
            item.remark,
            line ? lineStatusText(line) : '',
          ])
        })
      } else {
        rows.push([
          doc.sourceLabel,
          doc.companyName,
          doc.customerName,
          doc.docDate,
          doc.docNo,
          '（无明细）',
          '',
          '',
          '',
          '',
          '',
          '',
          '',
          '无明细',
        ])
      }

      rows.push([
        doc.sourceLabel,
        '',
        '',
        '',
        '',
        `小计（${modeLabel(doc.amountMode)}）`,
        '',
        '',
        '',
        '',
        centsToNumber(calc.subtotalCents),
        `税额 ${formatMoney(calc.taxCents)}`,
        `合计 ${formatYuan(calc.totalCents)}`,
        docSummaryStatus(doc, calc),
      ])
    }

    if (!companyName && group.docs.length > 1) {
      rows.push([
        '公司合计',
        group.name,
        '',
        '',
        '',
        `共 ${group.docs.length} 张单据`,
        '',
        '',
        '',
        '',
        centsToNumber(companySubtotal),
        `税额 ${formatMoney(companyTax)}`,
        `合计 ${formatYuan(companyTotal)}`,
        '多单据合并核算',
      ])
    }
  }

  if (companyName) {
    rows.push([
      '公司合计',
      companyName,
      '',
      '',
      '',
      `共 ${docs.length} 张单据`,
      '',
      '',
      '',
      '',
      centsToNumber(grandSubtotal),
      `税额 ${formatMoney(grandTax)}`,
      `合计 ${formatYuan(grandTotal)}`,
      '单公司导出',
    ])
  } else {
    rows.push([
      '全部汇总',
      '',
      '',
      '',
      '',
      `共 ${groups.length} 家公司 / ${docs.length} 张单据`,
      '',
      '',
      '',
      '',
      centsToNumber(grandSubtotal),
      `税额 ${formatMoney(grandTax)}`,
      `合计 ${formatYuan(grandTotal)}`,
      '',
    ])
  }

  const sheet = XLSX.utils.aoa_to_sheet(rows)
  sheet['!cols'] = [
    { wch: 10 },
    { wch: 22 },
    { wch: 22 },
    { wch: 12 },
    { wch: 16 },
    { wch: 20 },
    { wch: 16 },
    { wch: 8 },
    { wch: 8 },
    { wch: 10 },
    { wch: 12 },
    { wch: 16 },
    { wch: 20 },
    { wch: 30 },
  ]

  const workbook = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(
    workbook,
    sheet,
    companyName ? sanitizeSheetName(companyName) : '总台账',
  )
  XLSX.writeFile(workbook, exportFileName(companyName))
}
