<script setup lang="ts">
import { computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { errorMessage } from '@/api/client'
import MonthlyTrendChart from '@/components/MonthlyTrendChart.vue'
import type { MonthlyDatum } from '@/components/MonthlyTrendChart.vue'
import { useLedgerExport } from '@/composables/useLedgerExport'
import {
  activeDocuments,
  activePage,
  archiveCalculatedNow,
  archiveEligibleCount,
  archiveSettings,
  archivedDocuments,
  companyGroups,
  docCalcs,
  documents,
  duplicateMatches,
  ledgerSummary,
  removeDocument,
  restoreArchivedDocument,
  selectReview,
  setArchiveEnabled,
  setArchiveSchedule,
  statsSummary,
  workbenchView,
} from '@/store/ledger'
import type { DocumentCalc, LedgerDocument } from '@/types/ledger'
import {
  describeArchiveSchedule,
  formatDateKey,
  formatDateTime,
  nextArchiveDate,
} from '@/utils/archive'
import { formatMoney, formatYuan, modeLabel } from '@/utils/money'

const { showWarning, warningIssueText, requestExport, confirmExport, cancelExport } = useLedgerExport()

const statCards = computed(() => [
  {
    label: '识别单据总数',
    value: String(statsSummary.value.totalDocumentCount),
    unit: '张',
    hint: `共 ${statsSummary.value.companyCount} 家公司 · 已保存核算 ${statsSummary.value.calculatedDocumentCount} 张 · 草稿 ${statsSummary.value.pendingDocumentCount} 张 · 已归档 ${statsSummary.value.archivedDocumentCount} 张`,
    tone: 'blue',
  },
  {
    label: '累计核算金额',
    value: formatYuan(statsSummary.value.totalCents),
    unit: '',
    hint: '按各单据口径汇总的含税合计（含已归档单据）',
    tone: 'indigo',
  },
  {
    label: '待核算单据',
    value: String(statsSummary.value.pendingDocumentCount),
    unit: '张',
    hint:
      ledgerSummary.value.issueCount > 0
        ? `在册另有 ${ledgerSummary.value.issueCount} 项校验待处理`
        : `在册 ${statsSummary.value.activeDocumentCount} 张单据均已完成核算保存且校验通过`,
    tone: 'amber',
  },
  {
    label: '累计税额',
    value: formatYuan(statsSummary.value.taxCents),
    unit: '',
    hint: '按各单据核算口径自动计算（含已归档单据）',
    tone: 'green',
  },
])

const orderedDocs = computed<LedgerDocument[]>(() =>
  companyGroups.value.flatMap((group) => group.docs),
)

const archivedDocs = computed<LedgerDocument[]>(() =>
  archivedDocuments.value
    .slice()
    .sort((a, b) => Date.parse(b.archivedAt ?? '') - Date.parse(a.archivedAt ?? '')),
)

const dayOptions = Array.from({ length: 28 }, (_, index) => index + 1)
const monthOptions = Array.from({ length: 12 }, (_, index) => index + 1)

const scheduleText = computed(() => describeArchiveSchedule(archiveSettings.value))

const nextArchiveText = computed(() => {
  if (!archiveSettings.value.enabled) return '自动归档已关闭'
  return formatDateKey(nextArchiveDate(archiveSettings.value, new Date()))
})

const lastArchiveText = computed(() => formatDateTime(archiveSettings.value.lastArchiveAt))

const monthlyData = computed<MonthlyDatum[]>(() => {
  const now = new Date()
  const months: string[] = []
  for (let offset = 5; offset >= 0; offset -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth() - offset, 1)
    months.push(`${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`)
  }
  return months.map((month) => {
    let amountCents = 0
    let taxCents = 0
    for (const doc of documents.value) {
      if (!doc.docDate.startsWith(month)) continue
      const calc = docCalcs.value[doc.id]
      if (!calc) continue
      amountCents += calc.totalCents
      taxCents += calc.taxCents
    }
    return { month, amountCents, taxCents }
  })
})

function calcOf(doc: LedgerDocument): DocumentCalc {
  return docCalcs.value[doc.id]
}

function isDuplicate(doc: LedgerDocument): boolean {
  return !!duplicateMatches.value[doc.id]
}

function docIssueCount(doc: LedgerDocument): number {
  return calcOf(doc).issueCount + (isDuplicate(doc) ? 1 : 0)
}

function goWorkbench(): void {
  activePage.value = 'workbench'
}

function goLedger(): void {
  workbenchView.value = 'ledger'
  activePage.value = 'workbench'
}

function openReview(docId: string): void {
  selectReview(docId)
}

async function handleToggleArchive(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  try {
    await setArchiveEnabled(input.checked)
  } catch (error) {
    input.checked = archiveSettings.value.enabled
    ElMessage.error(`保存归档设置失败：${errorMessage(error)}`)
  }
}

async function handleCycleChange(event: Event): Promise<void> {
  const select = event.target as HTMLSelectElement
  try {
    await setArchiveSchedule({ cycle: select.value === 'yearly' ? 'yearly' : 'monthly' })
  } catch (error) {
    select.value = archiveSettings.value.cycle
    ElMessage.error(`保存归档设置失败：${errorMessage(error)}`)
  }
}

async function handleMonthChange(event: Event): Promise<void> {
  const select = event.target as HTMLSelectElement
  try {
    await setArchiveSchedule({ month: Number(select.value) })
  } catch (error) {
    select.value = String(archiveSettings.value.month)
    ElMessage.error(`保存归档设置失败：${errorMessage(error)}`)
  }
}

async function handleDayChange(event: Event): Promise<void> {
  const select = event.target as HTMLSelectElement
  try {
    await setArchiveSchedule({ day: Number(select.value) })
  } catch (error) {
    select.value = String(archiveSettings.value.day)
    ElMessage.error(`保存归档设置失败：${errorMessage(error)}`)
  }
}

async function handleArchiveNow(): Promise<void> {
  try {
    const count = await archiveCalculatedNow()
    if (count > 0) ElMessage.success(`已归档 ${count} 张已核销单据`)
    else ElMessage.info('当前没有已核销单据可归档')
  } catch (error) {
    ElMessage.error(`归档失败：${errorMessage(error)}`)
  }
}

async function handleRestore(doc: LedgerDocument): Promise<void> {
  try {
    const restored = await restoreArchivedDocument(doc.id)
    if (restored) ElMessage.success(`已将 ${doc.sourceLabel} 恢复为在册单据`)
  } catch (error) {
    ElMessage.error(`恢复失败：${errorMessage(error)}`)
  }
}

async function handleDelete(doc: LedgerDocument): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除「${doc.sourceLabel} · ${doc.companyName || '未填写公司'} · ${doc.customerName || '未填写客户'}」吗？删除后将从总台账与统计中移除。`,
      '删除单据',
      {
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  try {
    await removeDocument(doc.id)
    ElMessage.success('单据已删除')
  } catch (error) {
    ElMessage.error(`删除失败：${errorMessage(error)}`)
  }
}
</script>

<template>
  <div class="stats-view">
    <div class="stats-header">
      <div>
        <h1 class="page-title">数据概览</h1>
        <p class="page-sub">汇总在册与已归档单据：核算金额、税额、自动归档计划与近 6 个月趋势</p>
      </div>
      <div class="header-actions">
        <el-button @click="goWorkbench">返回工作台识别</el-button>
        <el-button :disabled="!activeDocuments.length" @click="goLedger">查看总台账</el-button>
        <el-button type="primary" :disabled="!activeDocuments.length" @click="requestExport">
          导出总台账 xlsx
        </el-button>
      </div>
    </div>

    <div v-if="showWarning" class="export-warning">
      <div class="warning-text">
        <strong>导出前检查：</strong>当前台账还有 {{ warningIssueText }}，导出的 xlsx
        仍会保留当前草稿内容。是否继续导出？
      </div>
      <div class="warning-actions">
        <el-button size="small" @click="cancelExport">先处理校验问题</el-button>
        <el-button size="small" type="warning" @click="confirmExport">仍然导出</el-button>
      </div>
    </div>

    <div class="stats-scroll">
      <div class="stat-cards">
        <div v-for="card in statCards" :key="card.label" class="stat-card" :class="card.tone">
          <div class="stat-label">{{ card.label }}</div>
          <div class="stat-value-row">
            <span class="stat-value">{{ card.value }}</span>
            <span v-if="card.unit" class="stat-unit">{{ card.unit }}</span>
          </div>
          <div class="stat-hint">{{ card.hint }}</div>
        </div>
      </div>

      <section class="panel archive-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">归档设置</div>
            <div class="panel-sub">
              已核销（已保存核算）的单据在归档日自动移入归档，默认每月归档一次；归档后从总台账移出，但仍保留并参与重复识别校验
            </div>
          </div>
          <span class="panel-count">已归档 {{ statsSummary.archivedDocumentCount }} 张</span>
        </div>

        <div class="archive-controls">
          <label class="archive-toggle">
            <input
              type="checkbox"
              :checked="archiveSettings.enabled"
              @change="handleToggleArchive"
            />
            <span>开启自动归档</span>
          </label>

          <div class="archive-field">
            <span class="archive-label">归档周期</span>
            <select
              class="archive-select"
              :value="archiveSettings.cycle"
              aria-label="归档周期"
              @change="handleCycleChange"
            >
              <option value="monthly">每月一次</option>
              <option value="yearly">每年一次</option>
            </select>
          </div>

          <div class="archive-field">
            <span class="archive-label">归档日</span>
            <select
              v-if="archiveSettings.cycle === 'yearly'"
              class="archive-select"
              :value="archiveSettings.month"
              aria-label="归档月份"
              @change="handleMonthChange"
            >
              <option v-for="month in monthOptions" :key="month" :value="month">
                {{ month }} 月
              </option>
            </select>
            <select
              class="archive-select"
              :value="archiveSettings.day"
              aria-label="归档日"
              @change="handleDayChange"
            >
              <option v-for="day in dayOptions" :key="day" :value="day">
                {{ archiveSettings.cycle === 'yearly' ? day + ' 日' : '每月 ' + day + ' 日' }}
              </option>
            </select>
          </div>

          <el-button
            type="primary"
            plain
            :disabled="archiveEligibleCount === 0"
            @click="handleArchiveNow"
          >
            立即归档已核销单据（{{ archiveEligibleCount }}）
          </el-button>
        </div>

        <div class="archive-summary">
          <span>归档计划：<strong>{{ scheduleText }}</strong></span>
          <span>下次自动归档：<strong>{{ nextArchiveText }}</strong></span>
          <span>上次归档：<strong>{{ lastArchiveText }}</strong></span>
          <span v-if="archiveEligibleCount > 0" class="archive-pending">
            当前有 {{ archiveEligibleCount }} 张已核销单据待归档
          </span>
          <span v-if="!archiveSettings.enabled" class="archive-off">自动归档已关闭，仍可手动归档</span>
        </div>
      </section>

      <section class="panel chart-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">近 6 个月核算趋势</div>
            <div class="panel-sub">按单据日期汇总含税金额与税额（单位：元，含已归档单据）</div>
          </div>
          <span class="panel-count">
            共 {{ documents.length }} 张（在册 {{ statsSummary.activeDocumentCount }} · 已归档
            {{ statsSummary.archivedDocumentCount }}）
          </span>
        </div>
        <div class="chart-box">
          <MonthlyTrendChart :data="monthlyData" />
        </div>
      </section>

      <section class="panel list-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">在册单据列表</div>
            <div class="panel-sub">按公司分组排列在册单据，可进入单图校对或删除不需要的单据</div>
          </div>
          <span class="panel-count">在册 {{ activeDocuments.length }} 张</span>
        </div>

        <div v-if="activeDocuments.length" class="doc-list">
          <div v-for="doc in orderedDocs" :key="doc.id" class="doc-row">
            <div class="doc-main">
              <button
                class="doc-thumb"
                type="button"
                title="进入单图校对"
                @click="openReview(doc.id)"
              >
                <img :src="doc.imageUrl" :alt="doc.sourceLabel" />
              </button>
              <div class="doc-info">
                <div class="doc-top">
                  <span class="doc-source">{{ doc.sourceLabel }}</span>
                  <span class="doc-company">{{ doc.companyName || '未填写公司' }}</span>
                </div>
                <div class="doc-meta">
                  客户：{{ doc.customerName || '未填写客户' }} · {{ doc.docNo || '无编号' }} ·
                  {{ doc.docDate }} · {{ modeLabel(doc.amountMode) }}
                </div>
              </div>
            </div>

            <div class="doc-figures">
              <div class="doc-figure">
                <span>小计</span>
                <strong>{{ formatMoney(calcOf(doc).subtotalCents) }}</strong>
              </div>
              <div class="doc-figure">
                <span>税额</span>
                <strong>{{ formatMoney(calcOf(doc).taxCents) }}</strong>
              </div>
              <div class="doc-figure total">
                <span>合计</span>
                <strong>{{ formatYuan(calcOf(doc).totalCents) }}</strong>
              </div>
            </div>

            <div class="doc-status">
              <span
                class="status-chip"
                :class="doc.status === 'calculated' ? 'ok' : 'info'"
              >
                {{ doc.status === 'calculated' ? '已保存核算' : '草稿待核算' }}
              </span>
              <span v-if="isDuplicate(doc)" class="status-chip danger">疑似重复待确认</span>
              <span v-if="docIssueCount(doc) > 0" class="status-chip warn">
                待处理 {{ docIssueCount(doc) }} 项
              </span>
              <span v-else class="status-chip ok">校验通过</span>
            </div>

            <div class="doc-actions">
              <button class="link-btn" type="button" @click="openReview(doc.id)">单图校对</button>
              <button class="link-btn danger" type="button" @click="handleDelete(doc)">删除</button>
            </div>
          </div>
        </div>

        <div v-else class="empty-state list-empty">
          <div class="empty-state-title">{{ archivedDocs.length ? '暂无在册单据' : '暂无单据数据' }}</div>
          <div class="empty-state-desc">
            {{
              archivedDocs.length
                ? `当前 ${archivedDocs.length} 张已核销单据已归档，可在下方归档区恢复，或继续上传识别新票据。`
                : '上传并识别完成后，单据会自动出现在这里并计入统计。'
            }}
          </div>
          <el-button type="primary" @click="goWorkbench">
            {{ archivedDocs.length ? '去工作台继续识别' : '去工作台上传识别' }}
          </el-button>
        </div>
      </section>

      <section class="panel list-panel archived-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">已归档单据</div>
            <div class="panel-sub">
              已核销单据按归档计划自动移入归档；仍参与重复识别校验，可恢复为在册单据
            </div>
          </div>
          <span class="panel-count">{{ archivedDocs.length }} 张</span>
        </div>

        <div v-if="archivedDocs.length" class="doc-list">
          <div v-for="doc in archivedDocs" :key="doc.id" class="doc-row archived-row">
            <div class="doc-main">
              <div class="doc-thumb archived-thumb">
                <img :src="doc.imageUrl" :alt="doc.sourceLabel" />
              </div>
              <div class="doc-info">
                <div class="doc-top">
                  <span class="doc-source">{{ doc.sourceLabel }}</span>
                  <span class="doc-company">{{ doc.companyName || '未填写公司' }}</span>
                </div>
                <div class="doc-meta">
                  客户：{{ doc.customerName || '未填写客户' }} · {{ doc.docNo || '无编号' }} ·
                  {{ doc.docDate }} · {{ modeLabel(doc.amountMode) }}
                </div>
              </div>
            </div>

            <div class="doc-figures">
              <div class="doc-figure">
                <span>小计</span>
                <strong>{{ formatMoney(calcOf(doc).subtotalCents) }}</strong>
              </div>
              <div class="doc-figure">
                <span>税额</span>
                <strong>{{ formatMoney(calcOf(doc).taxCents) }}</strong>
              </div>
              <div class="doc-figure total">
                <span>合计</span>
                <strong>{{ formatYuan(calcOf(doc).totalCents) }}</strong>
              </div>
            </div>

            <div class="doc-status">
              <span class="status-chip subtle">已归档</span>
              <span class="doc-archived-at">归档于 {{ formatDateTime(doc.archivedAt) }}</span>
            </div>

            <div class="doc-actions">
              <button class="link-btn" type="button" @click="handleRestore(doc)">恢复为在册</button>
              <button class="link-btn danger" type="button" @click="handleDelete(doc)">删除</button>
            </div>
          </div>
        </div>

        <div v-else class="empty-state archived-empty">
          <div class="empty-state-title">暂无已归档单据</div>
          <div class="empty-state-desc">
            单据保存核算（核销）后，将在设定的归档日自动移入这里；也可点击上方“立即归档已核销单据”手动归档。
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.stats-view {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 22px 0;
}

.stats-header {
  flex-shrink: 0;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px 20px;
  flex-wrap: wrap;
}

.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.2px;
}

.page-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--ink-3);
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.stats-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 18px;
}

.export-warning {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  flex-wrap: wrap;
  padding: 9px 14px;
  border-radius: 10px;
  border: 1px solid #f0d7a8;
  background: #fff8ec;
  color: #8a5a12;
  font-size: 12px;
  line-height: 1.6;
}

.warning-text strong {
  color: #7a4b06;
}

.warning-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.stat-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.stat-card {
  position: relative;
  overflow: hidden;
  padding: 15px 18px 14px 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #ffffff;
  box-shadow: var(--shadow);
}

.stat-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: var(--accent);
}

.stat-card.blue {
  --accent: #2f6bff;
}

.stat-card.indigo {
  --accent: #5a5fd6;
}

.stat-card.amber {
  --accent: #e09a2b;
}

.stat-card.green {
  --accent: #169c63;
}

.stat-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
}

.stat-value-row {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin-top: 6px;
}

.stat-value {
  font-size: 24px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.4px;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  white-space: nowrap;
}

.stat-unit {
  font-size: 12px;
  color: var(--ink-3);
}

.stat-hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.5;
}

.panel {
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 15px 18px 16px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.panel-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.panel-sub {
  margin-top: 3px;
  font-size: 12px;
  color: var(--ink-3);
}

.panel-count {
  flex-shrink: 0;
  padding: 4px 10px;
  border-radius: 999px;
  background: #f2f5fa;
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 500;
}

.archive-controls {
  display: flex;
  align-items: center;
  gap: 10px 18px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border: 1px solid var(--line-soft);
  border-radius: 10px;
  background: #f8faff;
}

.archive-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-2);
  cursor: pointer;
}

.archive-toggle input {
  width: 15px;
  height: 15px;
  accent-color: var(--blue);
  cursor: pointer;
}

.archive-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.archive-label {
  font-size: 12px;
  color: var(--ink-3);
}

.archive-select {
  height: 32px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #ffffff;
  color: var(--ink);
  font-size: 13px;
  outline: none;
}

.archive-select:focus {
  border-color: var(--blue);
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.12);
}

.archive-summary {
  display: flex;
  align-items: center;
  gap: 6px 18px;
  flex-wrap: wrap;
  margin-top: 10px;
  font-size: 12px;
  color: var(--ink-2);
}

.archive-summary strong {
  color: var(--ink);
  font-weight: 600;
}

.archive-pending {
  color: var(--warn);
}

.archive-off {
  color: var(--ink-3);
}

.chart-box {
  height: 300px;
}

.doc-list {
  display: flex;
  flex-direction: column;
}

.doc-row {
  display: grid;
  grid-template-columns: minmax(220px, 1.6fr) minmax(280px, 1.1fr) 112px 104px;
  align-items: center;
  gap: 8px 14px;
  padding: 10px 4px;
  border-bottom: 1px solid var(--line-soft);
}

.doc-row:last-child {
  border-bottom: 0;
}

.doc-main {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.doc-thumb {
  width: 62px;
  height: 46px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 7px;
  overflow: hidden;
  background: #eef2f8;
  flex-shrink: 0;
}

.doc-thumb:hover {
  border-color: var(--blue);
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.14);
}

.doc-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.doc-info {
  min-width: 0;
}

.doc-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.doc-source {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--blue-soft);
  color: var(--blue);
  font-size: 11px;
  font-weight: 700;
}

.doc-company {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.doc-meta {
  margin-top: 4px;
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.doc-figures {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 16px;
}

.doc-figure {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  min-width: 70px;
}

.doc-figure span {
  font-size: 11px;
  color: var(--ink-3);
}

.doc-figure strong {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.doc-figure.total strong {
  color: var(--blue);
}

.doc-status {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.doc-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

.archived-row {
  grid-template-columns: minmax(220px, 1.6fr) minmax(280px, 1.1fr) 138px 112px;
}

.archived-thumb {
  cursor: default;
}

.doc-archived-at {
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
}

.archived-empty {
  min-height: 150px;
}

.list-empty {
  min-height: 220px;
}

@media (max-width: 1200px) {
  .stat-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .doc-row {
    grid-template-columns: minmax(200px, 1.4fr) minmax(250px, 1.1fr) 108px;
  }

  .doc-actions {
    grid-column: 1 / -1;
    justify-content: flex-start;
    padding-left: 72px;
  }
}
</style>
