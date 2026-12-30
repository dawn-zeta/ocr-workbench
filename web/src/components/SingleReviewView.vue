<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { errorMessage } from '@/api/client'
import LineValidation from '@/components/LineValidation.vue'
import {
  activeDocuments,
  addLedgerItem,
  confirmLineDiff,
  confirmNotDuplicate,
  confirmTotalDiff,
  docCalcs,
  duplicateMatches,
  markDocEdited,
  markItemEdited,
  markModeChanged,
  removeDocument,
  removeLedgerItem,
  selectedDocId,
  workbenchView,
} from '@/store/ledger'
import type {
  AmountMode,
  DuplicateMatch,
  LedgerDocument,
  LedgerItem,
  LineCalc,
} from '@/types/ledger'
import { formatMoney, formatSignedYuan, formatYuan, modeLabel } from '@/utils/money'

const rawOpen = ref(false)
const reviewRootRef = ref<HTMLElement | null>(null)
const summaryRef = ref<HTMLElement | null>(null)
const summaryHeight = ref(0)
let summaryObserver: ResizeObserver | null = null

const summaryOffset = computed(() => `${summaryHeight.value}px`)

function observeSummary(el: HTMLElement | null): void {
  summaryObserver?.disconnect()
  summaryObserver = null
  if (!el) {
    summaryHeight.value = 0
    return
  }
  summaryHeight.value = Math.ceil(el.getBoundingClientRect().height)
  if (typeof ResizeObserver !== 'undefined') {
    summaryObserver = new ResizeObserver(() => {
      summaryHeight.value = Math.ceil(el.getBoundingClientRect().height)
    })
    summaryObserver.observe(el)
  }
}

function resizeCellTextarea(el: HTMLTextAreaElement): void {
  el.style.height = 'auto'
  const border = el.offsetHeight - el.clientHeight
  el.style.height = `${el.scrollHeight + border}px`
}

function resizeAllCellTextareas(): void {
  const root = reviewRootRef.value
  if (!root) return
  root
    .querySelectorAll<HTMLTextAreaElement>('textarea.cell-textarea')
    .forEach(resizeCellTextarea)
}

function handleCellInput(
  doc: LedgerDocument,
  item: LedgerItem,
  field: 'name' | 'spec',
  event: Event,
): void {
  const target = event.target
  if (target instanceof HTMLTextAreaElement) resizeCellTextarea(target)
  markItemEdited(doc, item, field)
}

function handleCellKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || event.isComposing) return
  event.preventDefault()
  const target = event.target
  if (target instanceof HTMLElement) target.blur()
}

watch(summaryRef, (el) => observeSummary(el), { flush: 'post' })
onMounted(() => {
  window.addEventListener('resize', resizeAllCellTextareas)
  nextTick(resizeAllCellTextareas)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeAllCellTextareas)
  summaryObserver?.disconnect()
})

const currentDoc = computed<LedgerDocument | null>(() => {
  if (!activeDocuments.value.length) return null
  const selected = selectedDocId.value
    ? activeDocuments.value.find((doc) => doc.id === selectedDocId.value)
    : null
  return selected ?? activeDocuments.value[0]
})

const currentDup = computed<DuplicateMatch | null>(() => {
  const doc = currentDoc.value
  return doc ? duplicateMatches.value[doc.id] ?? null : null
})

const currentDuplicateChip = computed(() => {
  const match = currentDup.value
  if (!match) return ''
  const archivedPrefix = match.otherArchived ? '已归档 ' : ''
  return `疑似重复 · 与${archivedPrefix}${match.otherLabel}（${match.reasons.join('、')}）`
})

const currentDuplicateTitle = computed(() => {
  const match = currentDup.value
  if (!match) return ''
  const archivedText = match.otherArchived ? '（已归档）' : ''
  return `与「${match.otherLabel} · ${match.otherNo || '无编号'} · ${
    match.otherDate || '无日期'
  } · ${formatYuan(match.otherTotalCents)}」疑似重复${archivedText}：${match.reasons.join('、')}`
})

async function handleRemoveCurrent(): Promise<void> {
  const doc = currentDoc.value
  if (!doc) return
  try {
    await ElMessageBox.confirm(
      `确定删除疑似重复的「${doc.sourceLabel} · ${doc.docNo || '无编号'}」吗？删除后将从总台账与统计中移除。`,
      '删除重复单据',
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
    ElMessage.success('重复单据已删除')
  } catch (error) {
    ElMessage.error(`删除失败：${errorMessage(error)}`)
  }
}

const currentCalc = computed(() => {
  const doc = currentDoc.value
  return doc ? docCalcs.value[doc.id] : null
})

const rows = computed<Array<{ item: LedgerItem; line: LineCalc }>>(() => {
  const doc = currentDoc.value
  if (!doc) return []
  const calc = docCalcs.value[doc.id]
  return doc.items.map((item) => ({ item, line: calc.lines[item.id] }))
})

watch(
  () => currentDoc.value?.id,
  async () => {
    rawOpen.value = false
    await nextTick()
    resizeAllCellTextareas()
  },
  { flush: 'post' },
)

function selectDoc(docId: string): void {
  selectedDocId.value = docId
  rawOpen.value = false
}

function backToLedger(): void {
  workbenchView.value = 'ledger'
}

function setMode(doc: LedgerDocument, mode: AmountMode): void {
  if (doc.amountMode === mode) return
  doc.amountMode = mode
  markModeChanged(doc)
}

function amountText(item: LedgerItem): string {
  const doc = currentDoc.value
  if (!doc) return '—'
  const cents = docCalcs.value[doc.id].lines[item.id]?.amountCents
  return cents === null || cents === undefined ? '—' : formatMoney(Number(cents))
}
</script>

<template>
  <div v-if="currentDoc && currentCalc" ref="reviewRootRef" class="single-review">
    <div class="review-tabs">
      <button
        v-for="doc in activeDocuments"
        :key="doc.id"
        class="doc-tab"
        :class="{ active: currentDoc.id === doc.id }"
        type="button"
        @click="selectDoc(doc.id)"
      >
        <img :src="doc.imageUrl" :alt="doc.sourceLabel" />
        <span class="doc-tab-meta">
          <span class="doc-tab-title">{{ doc.companyName || '未填写公司' }}</span>
          <span class="doc-tab-sub">
            {{ doc.customerName || '未填写客户' }} · {{ doc.docNo || '无编号' }} ·
            {{ doc.status === 'calculated' ? '已保存核算' : '草稿' }}
          </span>
        </span>
      </button>
    </div>

    <div class="review-layout">
      <section class="preview-pane">
        <div class="pane-head">
          <div class="pane-head-text">
            <div class="pane-title">原图预览</div>
            <div class="pane-sub">{{ currentDoc.sourceLabel }} · {{ currentDoc.filename }}</div>
          </div>
          <button class="link-btn" type="button" @click="backToLedger">返回总台账</button>
        </div>
        <div class="preview-canvas">
          <img :src="currentDoc.imageUrl" :alt="currentDoc.filename" />
        </div>
        <div class="preview-foot">
          <span>{{ currentDoc.docDate }}</span>
          <span
            class="status-chip"
            :class="currentDoc.status === 'calculated' ? 'ok' : 'info'"
          >
            {{ currentDoc.status === 'calculated' ? '已保存核算' : '草稿待核算' }}
          </span>
        </div>
      </section>

      <section class="editor-pane" :style="{ '--summary-offset': summaryOffset }">
        <div class="editor-head">
          <div class="editor-title-row">
            <div class="editor-title">{{ currentDoc.sourceLabel }} · 单图校对</div>
            <span
              class="status-chip"
              :class="currentDoc.status === 'calculated' ? 'ok' : 'info'"
            >
              {{ currentDoc.status === 'calculated' ? '已保存核算' : '草稿待核算' }}
            </span>
          </div>

          <div class="form-grid">
            <label class="field">
              <span class="field-label">公司名称</span>
              <input
                v-model="currentDoc.companyName"
                class="field-input"
                placeholder="单据抬头 / 销售方公司名称"
                title="单据抬头 / 销售方公司名称，总台账按公司名称分组"
                @input="markDocEdited(currentDoc)"
              />
            </label>
            <label class="field">
              <span class="field-label">客户名称</span>
              <input
                v-model="currentDoc.customerName"
                class="field-input"
                placeholder="客户名称"
                @input="markDocEdited(currentDoc)"
              />
            </label>
            <label class="field">
              <span class="field-label">单据编号</span>
              <input
                v-model="currentDoc.docNo"
                class="field-input"
                placeholder="单据编号"
                @input="markDocEdited(currentDoc)"
              />
            </label>
            <label class="field">
              <span class="field-label">单据日期</span>
              <input
                v-model="currentDoc.docDate"
                class="field-input"
                type="date"
                @input="markDocEdited(currentDoc)"
              />
            </label>
            <label class="field">
              <span class="field-label" title="小数税率，如 0.06 表示 6%；后续新增明细行默认使用此税率">
                新增行默认税率（如 0.06）
              </span>
              <input
                v-model="currentDoc.defaultTaxRate"
                class="field-input num"
                inputmode="decimal"
                placeholder="0.06"
                title="小数税率，如 0.06 表示 6%；后续新增明细行默认使用此税率"
                @input="markDocEdited(currentDoc)"
              />
            </label>
          </div>

          <div class="mode-row">
            <span class="mode-label">核算口径</span>
            <div class="mode-switch" role="group" aria-label="核算口径">
              <button
                class="mode-btn"
                :class="{ active: currentDoc.amountMode === 'exclusive' }"
                type="button"
                @click="setMode(currentDoc, 'exclusive')"
              >
                不含税
              </button>
              <button
                class="mode-btn"
                :class="{ active: currentDoc.amountMode === 'inclusive' }"
                type="button"
                @click="setMode(currentDoc, 'inclusive')"
              >
                含税
              </button>
            </div>
            <span class="mode-hint">
              {{
                currentDoc.amountMode === 'exclusive'
                  ? '行金额 = 数量 × 单价（不含税），行税额 = 行金额 × 税率'
                  : '行金额 = 数量 × 单价（含税），自动价税分离'
              }}
            </span>
          </div>
        </div>

        <div ref="summaryRef" class="review-summary">
          <div class="summary-metrics">
            <div class="metric">
              <span class="metric-label">小计（{{ modeLabel(currentDoc.amountMode) }}）</span>
              <span class="metric-value">{{ formatYuan(currentCalc.subtotalCents) }}</span>
            </div>
            <div class="metric">
              <span class="metric-label">税额</span>
              <span class="metric-value">{{ formatYuan(currentCalc.taxCents) }}</span>
            </div>
            <div class="metric primary">
              <span class="metric-label">合计</span>
              <span class="metric-value">{{ formatYuan(currentCalc.totalCents) }}</span>
            </div>
          </div>

          <div class="summary-check">
            <template v-if="currentDup">
              <span class="status-chip warn duplicate-chip" :title="currentDuplicateTitle">
                {{ currentDuplicateChip }}
              </span>
              <button
                class="link-btn"
                type="button"
                title="确认不是同一张单据，之后不再提醒；修改单据内容后会重新校验"
                @click="confirmNotDuplicate(currentDoc.id, currentDup.otherId)"
              >
                确认非重复
              </button>
              <button class="link-btn danger" type="button" @click="handleRemoveCurrent">
                删除此单
              </button>
            </template>
            <template v-if="currentCalc.totalDiffCents !== null">
              <template v-if="currentCalc.totalDiffCents !== 0">
                <template v-if="currentCalc.totalDiffPending">
                  <span class="status-chip warn">
                    合计差异待确认：原单 {{ formatYuan(currentDoc.recognizedTotalCents ?? 0) }} · 系统合计
                    {{ formatYuan(currentCalc.totalCents) }} · 差额
                    {{ formatSignedYuan(currentCalc.totalDiffCents) }}
                  </span>
                  <button class="link-btn" type="button" @click="confirmTotalDiff(currentDoc)">
                    确认合计差异
                  </button>
                </template>
                <span v-else class="status-chip subtle">
                  已确认合计差异（原单 {{ formatYuan(currentDoc.recognizedTotalCents ?? 0) }} · 差额
                  {{ formatSignedYuan(currentCalc.totalDiffCents) }}）
                </span>
              </template>
              <span v-else class="status-chip ok">系统合计与原单合计一致</span>
            </template>
            <span v-if="currentCalc.missingCount > 0" class="status-chip danger">
              {{ currentCalc.missingCount }} 项必填为空
            </span>
            <span v-if="currentCalc.rowDiffPendingCount > 0" class="status-chip warn">
              {{ currentCalc.rowDiffPendingCount }} 处行差异待确认
            </span>
            <span v-if="currentCalc.issueCount === 0 && !currentDup" class="status-chip ok">校验通过</span>
          </div>
        </div>

        <div class="review-table-wrap">
          <table class="review-table">
            <colgroup>
              <col style="width: 18%" />
              <col style="width: 15%" />
              <col style="width: 5%" />
              <col style="width: 6%" />
              <col style="width: 8%" />
              <col style="width: 9%" />
              <col style="width: 7%" />
              <col style="width: 10%" />
              <col style="width: 17%" />
              <col style="width: 5%" />
            </colgroup>
            <thead>
              <tr>
                <th>品名</th>
                <th>规格</th>
                <th>单位</th>
                <th class="th-num">数量</th>
                <th class="th-num">单价</th>
                <th class="th-num">金额</th>
                <th class="th-center" title="税率使用小数表示，如 0.06 表示 6%">税率</th>
                <th>备注</th>
                <th>校验</th>
                <th class="th-center">操作</th>
              </tr>
            </thead>
            <tbody v-if="rows.length">
              <tr
                v-for="row in rows"
                :key="row.item.id"
                :class="{
                  'row-missing': row.line.missingFields.length > 0,
                  'row-diff': row.line.diffPending,
                }"
              >
                <td>
                  <textarea
                    v-model="row.item.name"
                    class="cell-input cell-textarea"
                    :class="{ missing: row.line.missingFields.includes('品名') }"
                    rows="1"
                    placeholder="品名"
                    @input="handleCellInput(currentDoc, row.item, 'name', $event)"
                    @keydown="handleCellKeydown"
                  ></textarea>
                </td>
                <td>
                  <textarea
                    v-model="row.item.spec"
                    class="cell-input cell-textarea"
                    rows="1"
                    placeholder="规格"
                    @input="handleCellInput(currentDoc, row.item, 'spec', $event)"
                    @keydown="handleCellKeydown"
                  ></textarea>
                </td>
                <td>
                  <input
                    v-model="row.item.unit"
                    class="cell-input"
                    placeholder="单位"
                    @input="markItemEdited(currentDoc, row.item, 'unit')"
                  />
                </td>
                <td>
                  <input
                    v-model="row.item.qty"
                    class="cell-input num"
                    :class="{ missing: row.line.missingFields.includes('数量') }"
                    inputmode="decimal"
                    placeholder="0"
                    @input="markItemEdited(currentDoc, row.item, 'qty')"
                  />
                </td>
                <td>
                  <input
                    v-model="row.item.unitPrice"
                    class="cell-input num"
                    :class="{ missing: row.line.missingFields.includes('单价') }"
                    inputmode="decimal"
                    placeholder="0.00"
                    @input="markItemEdited(currentDoc, row.item, 'unitPrice')"
                  />
                </td>
                <td>
                  <div
                    class="calc-amount"
                    :class="{ empty: row.line.amountCents === null }"
                  >
                    {{ amountText(row.item) }}
                  </div>
                </td>
                <td>
                  <input
                    v-model="row.item.taxRate"
                    class="cell-input num"
                    :class="{ missing: row.line.missingFields.includes('税率') }"
                    inputmode="decimal"
                    placeholder="0.06"
                    title="小数税率，如 0.06 表示 6%"
                    @input="markItemEdited(currentDoc, row.item, 'taxRate')"
                  />
                </td>
                <td>
                  <input
                    v-model="row.item.remark"
                    class="cell-input"
                    placeholder="备注"
                    @input="markItemEdited(currentDoc, row.item, 'remark')"
                  />
                </td>
                <td>
                  <LineValidation
                    :item="row.item"
                    :calc="row.line"
                    @confirm="confirmLineDiff(currentDoc, row.item)"
                  />
                </td>
                <td class="cell-center">
                  <button
                    class="row-remove"
                    type="button"
                    title="删除该明细行"
                    @click="removeLedgerItem(currentDoc, row.item.id)"
                  >
                    ×
                  </button>
                </td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr>
                <td colspan="10" class="empty-items-cell">暂无明细，请点击下方“添加明细行”</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="table-foot">
          <button class="add-item-btn" type="button" @click="addLedgerItem(currentDoc)">
            ＋ 添加明细行
          </button>
        </div>

        <div class="raw-block">
          <button class="raw-toggle" type="button" @click="rawOpen = !rawOpen">
            <span class="raw-toggle-label">原始输出</span>
            <span class="raw-chevron" :class="{ open: rawOpen }"></span>
            <span class="raw-hint">{{ rawOpen ? '收起 OCR 原始文本' : '展开查看 OCR 原始文本' }}</span>
          </button>
          <div v-if="rawOpen" class="raw-panel">
            <div class="raw-meta">
              识别引擎：<span>{{ currentDoc.rawEngineName || '未记录（历史单据）' }}</span>
            </div>
            <pre v-if="currentDoc.rawOutput.trim()" class="raw-content">{{ currentDoc.rawOutput }}</pre>
            <div v-else class="raw-empty">该单据暂无 OCR 原始文本（历史示例单据未保存原始输出）</div>
          </div>
        </div>
      </section>
    </div>
  </div>

  <div v-else class="single-review">
    <div class="empty-card">
      <div class="empty-state">
        <div class="empty-state-title">暂无单据可校对</div>
        <div class="empty-state-desc">
          请先在工作台上传票据图片并开始识别，识别完成后即可在这里逐张对照原图校对。
        </div>
        <el-button type="primary" @click="backToLedger">返回总台账</el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.single-review {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.review-tabs {
  flex-shrink: 0;
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 1px;
}

.doc-tab {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 6px 12px 6px 7px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #ffffff;
  text-align: left;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
}

.doc-tab:hover {
  border-color: #b9cdf7;
}

.doc-tab.active {
  border-color: var(--blue);
  background: #f5f8ff;
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.12);
}

.doc-tab img {
  width: 40px;
  height: 30px;
  border-radius: 5px;
  object-fit: cover;
  background: #e9eef6;
  flex-shrink: 0;
}

.doc-tab-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.doc-tab-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.doc-tab-sub {
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
}

.review-layout {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(280px, 32%) minmax(0, 1fr);
  gap: 12px;
}

.preview-pane,
.editor-pane {
  min-height: 0;
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}

.preview-pane {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
}

.pane-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.pane-head-text {
  min-width: 0;
}

.pane-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.pane-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.preview-canvas {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: #edf1f7;
  overflow: hidden;
  padding: 10px;
}

.preview-canvas img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: 6px;
  box-shadow: 0 6px 18px rgba(23, 43, 84, 0.12);
  background: #ffffff;
}

.preview-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--ink-2);
}

.editor-pane {
  overflow: auto;
  padding: 0 16px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.editor-head {
  flex-shrink: 0;
  padding-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.editor-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.editor-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.form-grid {
  display: grid;
  grid-template-columns:
    minmax(0, 1.3fr)
    minmax(0, 1.2fr)
    minmax(0, 1fr)
    minmax(0, 1fr)
    minmax(0, 1.1fr);
  gap: 10px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.field-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--ink-3);
}

.field-input {
  width: 100%;
  height: 34px;
  padding: 0 9px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fbfcfe;
  color: var(--ink);
  font-size: 13px;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
}

.field-input:focus {
  border-color: var(--blue);
  background: #ffffff;
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.12);
}

.field-input.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.mode-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.mode-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
}

.mode-switch {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border-radius: 8px;
  background: #e9eef7;
}

.mode-btn {
  border: 0;
  border-radius: 6px;
  padding: 4px 12px;
  background: transparent;
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
}

.mode-btn.active {
  background: #ffffff;
  color: var(--blue);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(23, 43, 84, 0.12);
}

.mode-hint {
  font-size: 11px;
  color: var(--ink-3);
}

.review-table-wrap {
  flex: none;
  overflow: clip;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #ffffff;
}

.review-table {
  width: 100%;
  min-width: 720px;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
}

.review-table thead th {
  position: sticky;
  top: var(--summary-offset, 0px);
  z-index: 3;
  padding: 8px 6px;
  background: #f6f8fc;
  border-bottom: 1px solid var(--line);
  box-shadow: 0 2px 4px rgba(23, 43, 84, 0.04);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
  text-align: left;
  white-space: nowrap;
}

.review-table thead th.th-num {
  text-align: right;
}

.review-table thead th.th-center {
  text-align: center;
}

.review-table tbody td {
  padding: 5px 4px;
  border-bottom: 1px solid var(--line-soft);
  vertical-align: middle;
}

.review-table tbody tr:last-child td {
  border-bottom: 0;
}

.cell-textarea {
  display: block;
  height: auto;
  min-height: 32px;
  padding: 5px 6px;
  line-height: 20px;
  resize: none;
  overflow: hidden;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  field-sizing: content;
}

.calc-amount {
  height: 30px;
  line-height: 30px;
  padding: 0 5px;
  text-align: right;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.calc-amount.empty {
  color: var(--ink-3);
  font-weight: 400;
}

.cell-center {
  text-align: center;
}

.row-remove {
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-3);
  font-size: 16px;
  line-height: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.row-remove:hover {
  background: var(--danger-soft);
  color: var(--danger);
}

.empty-items-cell {
  padding: 22px 12px !important;
  text-align: center;
  font-size: 12px;
  color: var(--ink-3);
}

.table-foot {
  flex-shrink: 0;
  display: flex;
  justify-content: flex-start;
}

.add-item-btn {
  border: 1px dashed #b9cdf7;
  border-radius: 8px;
  padding: 6px 12px;
  background: #f7faff;
  color: var(--blue);
  font-size: 12px;
  font-weight: 600;
}

.add-item-btn:hover {
  border-color: var(--blue);
  background: var(--blue-soft);
}

.review-summary {
  position: sticky;
  top: 0;
  z-index: 4;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #f8faff;
  box-shadow: 0 4px 12px rgba(23, 43, 84, 0.08);
}

.summary-metrics {
  display: flex;
  align-items: stretch;
  gap: 12px;
  flex-wrap: wrap;
}

.metric {
  flex: 1;
  min-width: 130px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 12px;
  border-radius: 9px;
  background: #ffffff;
  border: 1px solid var(--line-soft);
}

.metric-label {
  font-size: 11px;
  color: var(--ink-3);
}

.metric-value {
  font-size: 18px;
  font-weight: 700;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.metric.primary {
  background: var(--blue-soft);
  border-color: #cddcff;
}

.metric.primary .metric-value {
  color: var(--blue);
}

.summary-check {
  display: flex;
  align-items: center;
  gap: 6px 10px;
  flex-wrap: wrap;
}

.duplicate-chip {
  max-width: 100%;
  white-space: normal;
  text-align: left;
}

.raw-block {
  flex-shrink: 0;
  border-top: 1px dashed var(--line);
  padding-top: 8px;
}

.raw-toggle {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: 0;
  background: transparent;
  padding: 2px 0;
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
}

.raw-toggle-label {
  color: var(--ink);
}

.raw-chevron {
  width: 7px;
  height: 7px;
  border-right: 2px solid var(--ink-2);
  border-bottom: 2px solid var(--ink-2);
  transform: rotate(45deg) translateY(-2px);
  transition: transform 0.15s ease;
}

.raw-chevron.open {
  transform: rotate(-135deg) translateY(-1px);
}

.raw-hint {
  font-size: 11px;
  font-weight: 400;
  color: var(--ink-3);
}

.raw-content {
  margin: 6px 0 0;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #f7f9fc;
  color: #34425a;
  font-family: ui-monospace, SFMono-Regular, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.raw-panel {
  display: flex;
  flex-direction: column;
}

.raw-meta {
  margin-top: 8px;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.5;
}

.raw-meta span {
  color: var(--ink);
  font-weight: 600;
}

.raw-empty {
  margin-top: 6px;
  padding: 12px;
  border: 1px dashed var(--line);
  border-radius: 10px;
  background: #f7f9fc;
  color: var(--ink-3);
  font-size: 12px;
  line-height: 1.6;
}

.empty-card {
  flex: 1;
  min-height: 0;
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}

@media (max-width: 1024px) {
  .form-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
