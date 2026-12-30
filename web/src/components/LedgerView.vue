<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { errorMessage } from '@/api/client'
import LineValidation from '@/components/LineValidation.vue'
import SourceCell from '@/components/SourceCell.vue'
import {
  activeDocuments,
  addLedgerItem,
  companyGroups,
  confirmLineDiff,
  confirmNotDuplicate,
  confirmTotalDiff,
  docCalcs,
  duplicateMatches,
  ledgerSummary,
  markDocEdited,
  markItemEdited,
  markModeChanged,
  removeDocument,
  removeLedgerItem,
  renameCompany,
  selectReview,
} from '@/store/ledger'
import type { CompanyGroup } from '@/store/ledger'
import type {
  AmountMode,
  DocumentCalc,
  DuplicateMatch,
  LedgerDocument,
  LedgerItem,
  LineCalc,
} from '@/types/ledger'
import { normalizeCompanyName } from '@/utils/companyGroups'
import { formatMoney, formatSignedYuan, formatYuan } from '@/utils/money'

const emit = defineEmits<{
  (e: 'export-company', group: CompanyGroup): void
}>()

function calcOf(doc: LedgerDocument): DocumentCalc {
  return docCalcs.value[doc.id]
}

function lineOf(doc: LedgerDocument, item: LedgerItem): LineCalc {
  return docCalcs.value[doc.id].lines[item.id]
}

function amountText(doc: LedgerDocument, item: LedgerItem): string {
  const cents = lineOf(doc, item).amountCents
  return cents === null ? '—' : formatMoney(Number(cents))
}

function setMode(doc: LedgerDocument, mode: AmountMode): void {
  if (doc.amountMode === mode) return
  doc.amountMode = mode
  markModeChanged(doc)
}

function handleCompanyChange(group: CompanyGroup, event: Event): void {
  renameCompany(group, (event.target as HTMLInputElement).value)
}

function handleDocCompanyChange(doc: LedgerDocument, event: Event): void {
  const value = normalizeCompanyName((event.target as HTMLInputElement).value)
  doc.companyName = value
  ;(event.target as HTMLInputElement).value = value
  markDocEdited(doc)
}

function blurOnEnter(event: KeyboardEvent): void {
  const target = event.target as HTMLInputElement
  target.blur()
}

function duplicateOf(doc: LedgerDocument): DuplicateMatch | null {
  return duplicateMatches.value[doc.id] ?? null
}

function duplicateChipText(doc: LedgerDocument): string {
  const match = duplicateOf(doc)
  if (!match) return ''
  const archivedPrefix = match.otherArchived ? '已归档 ' : ''
  return `疑似重复 · 与${archivedPrefix}${match.otherLabel}（${match.reasons.join('、')}）`
}

function duplicateTitle(doc: LedgerDocument): string {
  const match = duplicateOf(doc)
  if (!match) return ''
  const archivedText = match.otherArchived ? '（已归档）' : ''
  return `与「${match.otherLabel} · ${match.otherNo || '无编号'} · ${
    match.otherDate || '无日期'
  } · ${formatYuan(match.otherTotalCents)}」疑似重复${archivedText}：${match.reasons.join('、')}`
}

async function handleRemoveDuplicate(doc: LedgerDocument): Promise<void> {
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
</script>

<template>
  <div class="ledger-view">
    <div class="ledger-table-wrap">
      <table v-if="activeDocuments.length" class="ledger-table">
        <colgroup>
          <col style="width: 86px" />
          <col style="width: 150px" />
          <col style="width: 140px" />
          <col style="width: 112px" />
          <col style="width: 120px" />
          <col style="width: 126px" />
          <col style="width: 112px" />
          <col style="width: 56px" />
          <col style="width: 64px" />
          <col style="width: 82px" />
          <col style="width: 88px" />
          <col style="width: 70px" />
          <col style="width: 120px" />
          <col style="width: 150px" />
          <col style="width: 44px" />
        </colgroup>

        <thead>
          <tr>
            <th>来源图片</th>
            <th>公司名称</th>
            <th>客户名称</th>
            <th>单据日期</th>
            <th>单据编号</th>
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

        <tbody v-for="group in companyGroups" :key="group.key" class="company-group">
          <tr class="company-header-row">
            <td colspan="15">
              <div class="company-header">
                <div class="company-left">
                  <span class="company-badge">公司核算</span>
                  <input
                    class="company-name-input"
                    :value="group.name"
                    placeholder="填写公司名称"
                    title="修改后按回车或移出焦点，将同步更新本组所有单据的公司名称；名称相同的公司会自动合并"
                    @change="handleCompanyChange(group, $event)"
                    @keydown.enter="blurOnEnter"
                  />
                  <span class="company-meta">
                    {{ group.docs.length }} 张单据 · {{ group.itemCount }} 行明细
                  </span>
                  <span
                    class="status-chip"
                    :class="group.pendingDocumentCount ? 'info' : 'ok'"
                  >
                    {{
                      group.pendingDocumentCount
                        ? `草稿待核算 ${group.pendingDocumentCount}`
                        : '已全部保存核算'
                    }}
                  </span>
                  <span v-if="group.issueCount > 0" class="status-chip warn">
                    待处理 {{ group.issueCount }} 项
                  </span>
                  <span v-else class="status-chip ok">校验通过</span>
                  <button
                    class="company-export-btn"
                    type="button"
                    :title="`仅导出「${group.name}」的 ${group.docs.length} 张在册单据为 xlsx`"
                    @click="emit('export-company', group)"
                  >
                    导出该公司 xlsx
                  </button>
                </div>

                <div class="group-totals">
                  <div class="total-item">
                    <span class="t-label">小计</span>
                    <span class="t-value">{{ formatMoney(group.subtotalCents) }}</span>
                  </div>
                  <div class="total-item">
                    <span class="t-label">税额</span>
                    <span class="t-value">{{ formatMoney(group.taxCents) }}</span>
                  </div>
                  <div class="total-item strong">
                    <span class="t-label">公司合计</span>
                    <span class="t-value">{{ formatYuan(group.totalCents) }}</span>
                  </div>
                </div>
              </div>
            </td>
          </tr>

          <template v-for="doc in group.docs" :key="doc.id">
            <template v-if="doc.items.length">
            <tr
              v-for="(item, itemIndex) in doc.items"
              :key="item.id"
              class="item-row"
              :class="{
                'row-missing': lineOf(doc, item).missingFields.length > 0,
                'row-diff': lineOf(doc, item).diffPending,
              }"
            >
              <template v-if="itemIndex === 0">
                <td :rowspan="doc.items.length" class="col-source source-cell">
                  <SourceCell :doc="doc" @open="selectReview" />
                </td>
                <td :rowspan="doc.items.length" class="col-company header-cell">
                  <input
                    :value="doc.companyName"
                    class="cell-input header-input"
                    placeholder="公司名称"
                    title="单据抬头 / 销售方公司名称，修改后自动按新公司分组"
                    @change="handleDocCompanyChange(doc, $event)"
                    @keydown.enter="blurOnEnter"
                  />
                </td>
                <td :rowspan="doc.items.length" class="col-customer header-cell">
                  <input
                    v-model="doc.customerName"
                    class="cell-input header-input"
                    placeholder="客户名称"
                    @input="markDocEdited(doc)"
                  />
                </td>
                <td :rowspan="doc.items.length" class="col-date header-cell">
                  <input
                    v-model="doc.docDate"
                    class="cell-input header-input date-input"
                    type="date"
                    @input="markDocEdited(doc)"
                  />
                </td>
                <td :rowspan="doc.items.length" class="col-docno header-cell">
                  <input
                    v-model="doc.docNo"
                    class="cell-input header-input"
                    placeholder="单据编号"
                    @input="markDocEdited(doc)"
                  />
                </td>
              </template>

              <td class="col-name">
                <input
                  v-model="item.name"
                  class="cell-input"
                  :class="{ missing: lineOf(doc, item).missingFields.includes('品名') }"
                  placeholder="品名"
                  @input="markItemEdited(doc, item, 'name')"
                />
              </td>
              <td class="col-spec">
                <input
                  v-model="item.spec"
                  class="cell-input"
                  placeholder="规格"
                  @input="markItemEdited(doc, item, 'spec')"
                />
              </td>
              <td class="col-unit">
                <input
                  v-model="item.unit"
                  class="cell-input"
                  placeholder="单位"
                  @input="markItemEdited(doc, item, 'unit')"
                />
              </td>
              <td class="col-qty">
                <input
                  v-model="item.qty"
                  class="cell-input num"
                  :class="{ missing: lineOf(doc, item).missingFields.includes('数量') }"
                  inputmode="decimal"
                  placeholder="0"
                  @input="markItemEdited(doc, item, 'qty')"
                />
              </td>
              <td class="col-price">
                <input
                  v-model="item.unitPrice"
                  class="cell-input num"
                  :class="{ missing: lineOf(doc, item).missingFields.includes('单价') }"
                  inputmode="decimal"
                  placeholder="0.00"
                  @input="markItemEdited(doc, item, 'unitPrice')"
                />
              </td>
              <td class="col-amount">
                <div class="calc-amount" :class="{ empty: lineOf(doc, item).amountCents === null }">
                  {{ amountText(doc, item) }}
                </div>
              </td>
              <td class="col-rate">
                <input
                  v-model="item.taxRate"
                  class="cell-input num"
                  :class="{ missing: lineOf(doc, item).missingFields.includes('税率') }"
                  inputmode="decimal"
                  placeholder="0.06"
                  title="小数税率，如 0.06 表示 6%"
                  @input="markItemEdited(doc, item, 'taxRate')"
                />
              </td>
              <td class="col-remark">
                <input
                  v-model="item.remark"
                  class="cell-input"
                  placeholder="备注"
                  @input="markItemEdited(doc, item, 'remark')"
                />
              </td>
              <td class="col-validation">
                <LineValidation
                  :item="item"
                  :calc="lineOf(doc, item)"
                  @confirm="confirmLineDiff(doc, item)"
                />
              </td>
              <td class="col-actions">
                <button
                  class="row-remove"
                  type="button"
                  title="删除该明细行"
                  @click="removeLedgerItem(doc, item.id)"
                >
                  ×
                </button>
              </td>
            </tr>
          </template>

          <template v-else>
            <tr class="empty-doc-row">
              <td class="col-source source-cell">
                <SourceCell :doc="doc" @open="selectReview" />
              </td>
              <td class="col-company header-cell">
                <input
                  :value="doc.companyName"
                  class="cell-input header-input"
                  placeholder="公司名称"
                  title="单据抬头 / 销售方公司名称，修改后自动按新公司分组"
                  @change="handleDocCompanyChange(doc, $event)"
                  @keydown.enter="blurOnEnter"
                />
              </td>
              <td class="col-customer header-cell">
                <input
                  v-model="doc.customerName"
                  class="cell-input header-input"
                  placeholder="客户名称"
                  @input="markDocEdited(doc)"
                />
              </td>
              <td class="col-date header-cell">
                <input
                  v-model="doc.docDate"
                  class="cell-input header-input date-input"
                  type="date"
                  @input="markDocEdited(doc)"
                />
              </td>
              <td class="col-docno header-cell">
                <input
                  v-model="doc.docNo"
                  class="cell-input header-input"
                  placeholder="单据编号"
                  @input="markDocEdited(doc)"
                />
              </td>
              <td colspan="10" class="empty-items-cell">暂无明细，请点击下方“添加明细”</td>
            </tr>
          </template>

          <tr class="group-summary-row">
            <td colspan="15">
              <div class="group-summary">
                <div class="group-left">
                  <span
                    class="status-chip"
                    :class="doc.status === 'calculated' ? 'ok' : 'info'"
                  >
                    {{ doc.status === 'calculated' ? '已保存核算' : '草稿待核算' }}
                  </span>
                  <span class="group-title">{{ doc.sourceLabel }} · {{ doc.docNo || '无单据编号' }}</span>
                  <template v-if="duplicateOf(doc)">
                    <span class="status-chip warn duplicate-chip" :title="duplicateTitle(doc)">
                      {{ duplicateChipText(doc) }}
                    </span>
                    <button
                      class="link-btn"
                      type="button"
                      title="确认不是同一张单据，之后不再提醒；修改单据内容后会重新校验"
                      @click="confirmNotDuplicate(doc.id, duplicateOf(doc)?.otherId ?? '')"
                    >
                      确认非重复
                    </button>
                    <button
                      class="link-btn danger"
                      type="button"
                      @click="handleRemoveDuplicate(doc)"
                    >
                      删除此单
                    </button>
                  </template>
                  <div class="mode-switch" role="group" aria-label="核算口径">
                    <button
                      class="mode-btn"
                      :class="{ active: doc.amountMode === 'exclusive' }"
                      type="button"
                      @click="setMode(doc, 'exclusive')"
                    >
                      不含税
                    </button>
                    <button
                      class="mode-btn"
                      :class="{ active: doc.amountMode === 'inclusive' }"
                      type="button"
                      @click="setMode(doc, 'inclusive')"
                    >
                      含税
                    </button>
                  </div>
                  <span class="mode-hint">
                    {{ doc.amountMode === 'exclusive' ? '金额 = 数量 × 单价，另计税额' : '金额为含税价，自动价税分离' }}
                  </span>
                  <button class="link-btn" type="button" @click="addLedgerItem(doc)">＋ 添加明细</button>
                </div>

                <div class="group-right">
                  <div
                    v-if="calcOf(doc).totalDiffCents !== null && calcOf(doc).totalDiffCents !== 0"
                    class="doc-diff"
                  >
                    <template v-if="calcOf(doc).totalDiffPending">
                      <span class="status-chip warn">
                        原单合计 {{ formatYuan(doc.recognizedTotalCents ?? 0) }} · 差
                        {{ formatSignedYuan(calcOf(doc).totalDiffCents ?? 0) }}
                      </span>
                      <button class="link-btn" type="button" @click="confirmTotalDiff(doc)">
                        确认合计差异
                      </button>
                    </template>
                    <span v-else class="status-chip subtle">已确认合计差异</span>
                  </div>

                  <div class="group-totals">
                    <div class="total-item">
                      <span class="t-label">小计</span>
                      <span class="t-value">{{ formatMoney(calcOf(doc).subtotalCents) }}</span>
                    </div>
                    <div class="total-item">
                      <span class="t-label">税额</span>
                      <span class="t-value">{{ formatMoney(calcOf(doc).taxCents) }}</span>
                    </div>
                    <div class="total-item strong">
                      <span class="t-label">合计</span>
                      <span class="t-value">{{ formatYuan(calcOf(doc).totalCents) }}</span>
                    </div>
                  </div>
                </div>
              </div>
            </td>
          </tr>
          </template>
        </tbody>

        <tfoot>
          <tr class="grand-total-row">
            <td colspan="15">
              <div class="grand-total">
                <div class="grand-left">
                  <span class="grand-badge">全部汇总</span>
                  <span class="grand-desc">
                    共 {{ ledgerSummary.companyCount }} 家公司 · {{ ledgerSummary.documentCount }} 张单据 · 草稿
                    {{ ledgerSummary.pendingDocumentCount }} · 已保存 {{ ledgerSummary.calculatedDocumentCount }}
                    · 已归档 {{ ledgerSummary.archivedCount }}
                  </span>
                  <span v-if="ledgerSummary.issueCount === 0" class="status-chip ok">校验通过</span>
                  <span v-else class="status-chip warn">待处理 {{ ledgerSummary.issueCount }} 项</span>
                </div>
                <div class="grand-totals">
                  <div class="total-item">
                    <span class="t-label">小计合计</span>
                    <span class="t-value">{{ formatYuan(ledgerSummary.subtotalCents) }}</span>
                  </div>
                  <div class="total-item">
                    <span class="t-label">税额合计</span>
                    <span class="t-value">{{ formatYuan(ledgerSummary.taxCents) }}</span>
                  </div>
                  <div class="total-item strong">
                    <span class="t-label">含税总计</span>
                    <span class="t-value">{{ formatYuan(ledgerSummary.totalCents) }}</span>
                  </div>
                </div>
              </div>
            </td>
          </tr>
        </tfoot>
      </table>

      <div v-else class="empty-state">
        <div class="empty-state-title">
          {{ ledgerSummary.archivedCount ? '在册总台账为空' : '总台账为空' }}
        </div>
        <div v-if="ledgerSummary.archivedCount" class="empty-state-desc">
          当前有 {{ ledgerSummary.archivedCount }} 张已核销单据已归档，可在“数据概览”的已归档单据中查看或恢复；也可以继续上传识别新票据，新单据仍会与已归档单据比对重复。
        </div>
        <div v-else class="empty-state-desc">
          请在上方上传票据图片、拖拽/粘贴图片，或打开摄像头拍照，点击“开始识别”后，识别结果会自动合并到这里形成一张全宽可编辑总台账。
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ledger-view {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ledger-table-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}

.ledger-table {
  width: 100%;
  min-width: 1520px;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
}

.ledger-table thead th {
  position: sticky;
  top: 0;
  z-index: 4;
  padding: 10px 8px;
  background: #f6f8fc;
  border-bottom: 1px solid var(--line);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
  text-align: left;
  white-space: nowrap;
}

.ledger-table thead th.th-num {
  text-align: right;
}

.ledger-table thead th.th-center {
  text-align: center;
}

.ledger-table tbody td {
  padding: 6px 6px;
  border-bottom: 1px solid var(--line-soft);
  background: #ffffff;
  vertical-align: middle;
}

.ledger-table tbody td.header-cell {
  vertical-align: top;
  padding: 8px 6px;
  border-right: 1px solid var(--line-soft);
}

.ledger-table tbody td.source-cell {
  vertical-align: top;
  padding: 8px 6px;
  background: #fbfcfe;
  border-right: 1px solid var(--line-soft);
}

.header-input {
  font-weight: 600;
}

.date-input {
  font-size: 12px;
  padding: 0 2px;
}

.calc-amount {
  height: 32px;
  line-height: 32px;
  padding: 0 6px;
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

.col-actions,
.col-rate {
  text-align: center;
}

.empty-items-cell {
  padding: 22px 12px !important;
  text-align: center;
  font-size: 12px;
  color: var(--ink-3);
}

.company-header-row td {
  padding: 10px 14px;
  background: linear-gradient(90deg, #ebf2ff 0%, #f6f9ff 60%, #ffffff 100%);
  border-top: 1px solid #cfdefb;
  border-bottom: 1px solid #d8e4fb;
}

.company-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px 18px;
  flex-wrap: wrap;
}

.company-left {
  display: flex;
  align-items: center;
  gap: 8px 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.company-badge {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--blue);
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.6;
  white-space: nowrap;
}

.company-name-input {
  width: 220px;
  max-width: 100%;
  height: 30px;
  padding: 0 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-size: 15px;
  font-weight: 700;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    box-shadow 0.15s ease;
}

.company-name-input:hover {
  border-color: #c3d5fb;
  background: rgba(255, 255, 255, 0.72);
}

.company-name-input:focus {
  outline: none;
  border-color: var(--blue);
  background: #ffffff;
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.14);
}

.company-meta {
  font-size: 12px;
  color: var(--ink-3);
  white-space: nowrap;
}

.group-summary-row td {
  padding: 9px 14px;
  background: #f8faff;
  border-top: 1px solid #e1e9f5;
  border-bottom: 1px solid #e6ecf6;
}

.group-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px 20px;
  flex-wrap: wrap;
}

.group-left {
  display: flex;
  align-items: center;
  gap: 8px 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.group-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.duplicate-chip {
  max-width: 430px;
  overflow: hidden;
  text-overflow: ellipsis;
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
  padding: 3px 9px;
  background: transparent;
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.5;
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
  white-space: nowrap;
}

.group-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px 18px;
  flex-wrap: wrap;
}

.doc-diff {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.company-export-btn {
  flex-shrink: 0;
  height: 30px;
  padding: 0 11px;
  border: 1px solid #bfd3fb;
  border-radius: 7px;
  background: #ffffff;
  color: var(--blue);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  transition:
    border-color 0.15s ease,
    background 0.15s ease,
    box-shadow 0.15s ease;
}

.company-export-btn:hover {
  border-color: var(--blue);
  background: var(--blue-soft);
}

.company-export-btn:focus-visible {
  outline: none;
  border-color: var(--blue);
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.18);
}

.group-totals,
.grand-totals {
  display: flex;
  align-items: center;
  gap: 18px;
}

.total-item {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 76px;
  text-align: right;
}

.t-label {
  font-size: 11px;
  color: var(--ink-3);
}

.t-value {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.total-item.strong .t-value {
  font-size: 16px;
  font-weight: 700;
  color: var(--blue);
}

.grand-total-row td {
  padding: 14px 18px;
  background: linear-gradient(120deg, #14233f, #1e3560);
  border-bottom: 0;
}

.grand-total {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 24px;
  flex-wrap: wrap;
}

.grand-left {
  display: flex;
  align-items: center;
  gap: 8px 12px;
  flex-wrap: wrap;
}

.grand-badge {
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}

.grand-desc {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.72);
}

.grand-total .t-label {
  color: rgba(255, 255, 255, 0.65);
}

.grand-total .t-value {
  color: #ffffff;
}

.grand-total .total-item.strong .t-value {
  color: #9fc0ff;
  font-size: 18px;
}
</style>
