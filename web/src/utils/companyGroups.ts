import type { LedgerDocument } from '@/types/ledger'

export interface CompanyGroupBase {
  key: string
  name: string
  docs: LedgerDocument[]
}

export function normalizeCompanyName(raw: string): string {
  return raw.replace(/\s+/g, ' ').trim()
}

export function companyKeyOf(doc: LedgerDocument): string {
  const normalized = normalizeCompanyName(doc.companyName)
  return normalized ? `company:${normalized.toLowerCase()}` : `unassigned:${doc.id}`
}

export function groupDocumentsByCompany(docs: LedgerDocument[]): CompanyGroupBase[] {
  const map = new Map<string, CompanyGroupBase>()
  for (const doc of docs) {
    const key = companyKeyOf(doc)
    let group = map.get(key)
    if (!group) {
      group = {
        key,
        name: normalizeCompanyName(doc.companyName) || '未填写公司',
        docs: [],
      }
      map.set(key, group)
    }
    group.docs.push(doc)
  }
  return Array.from(map.values())
}
