import type { ArchiveSettings } from '@/types/ledger'

export function createDefaultArchiveSettings(now = new Date()): ArchiveSettings {
  return {
    enabled: true,
    cycle: 'monthly',
    month: 1,
    day: 1,
    lastCheckedAt: now.toISOString(),
    lastArchiveAt: null,
  }
}

function clampInt(value: unknown, min: number, max: number, fallback: number): number {
  const num = typeof value === 'number' ? Math.trunc(value) : Number(value)
  if (!Number.isFinite(num)) return fallback
  return Math.min(max, Math.max(min, num))
}

export function sanitizeArchiveSettings(raw: unknown, now = new Date()): ArchiveSettings {
  const fallback = createDefaultArchiveSettings(now)
  if (!raw || typeof raw !== 'object') return fallback
  const value = raw as Partial<ArchiveSettings>
  const lastCheckedAt =
    typeof value.lastCheckedAt === 'string' && !Number.isNaN(Date.parse(value.lastCheckedAt))
      ? value.lastCheckedAt
      : fallback.lastCheckedAt
  const lastArchiveAt =
    typeof value.lastArchiveAt === 'string' && !Number.isNaN(Date.parse(value.lastArchiveAt))
      ? value.lastArchiveAt
      : null
  return {
    enabled: typeof value.enabled === 'boolean' ? value.enabled : fallback.enabled,
    cycle: value.cycle === 'yearly' ? 'yearly' : 'monthly',
    month: clampInt(value.month, 1, 12, fallback.month),
    day: clampInt(value.day, 1, 28, fallback.day),
    lastCheckedAt,
    lastArchiveAt,
  }
}

function scheduledDate(settings: ArchiveSettings, year: number, monthIndex: number): Date {
  return new Date(year, monthIndex, settings.day, 0, 0, 0, 0)
}

export function nextArchiveDate(settings: ArchiveSettings, now = new Date()): Date {
  if (settings.cycle === 'monthly') {
    const thisMonth = scheduledDate(settings, now.getFullYear(), now.getMonth())
    if (thisMonth.getTime() > now.getTime()) return thisMonth
    return scheduledDate(settings, now.getFullYear(), now.getMonth() + 1)
  }
  const thisYear = scheduledDate(settings, now.getFullYear(), settings.month - 1)
  if (thisYear.getTime() > now.getTime()) return thisYear
  return scheduledDate(settings, now.getFullYear() + 1, settings.month - 1)
}

export function formatDateKey(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '暂无'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '暂无'
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${formatDateKey(date)} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function describeArchiveSchedule(settings: ArchiveSettings): string {
  return settings.cycle === 'monthly'
    ? `每月 ${settings.day} 日`
    : `每年 ${settings.month} 月 ${settings.day} 日`
}
