<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { errorMessage } from '@/api/client'
import LedgerView from '@/components/LedgerView.vue'
import OperationBar from '@/components/OperationBar.vue'
import SingleReviewView from '@/components/SingleReviewView.vue'
import { useLedgerExport } from '@/composables/useLedgerExport'
import {
  addFiles,
  cancelRecognition,
  cancelling,
  clearPending,
  pendingImages,
  progressDone,
  progressTotal,
  recognizing,
  removePending,
  retryPending,
  startRecognition,
} from '@/composables/useOcrQueue'
import { activeEngineId, engines, setActiveEngine } from '@/store/engines'
import {
  activeDocuments,
  activePage,
  draftSavedAt,
  ledgerSaveError,
  ledgerSummary,
  saveCalculated,
  selectedDocId,
  workbenchView,
} from '@/store/ledger'

const {
  showWarning,
  warningIssueText,
  warningScopeText,
  requestExport,
  requestExportCompany,
  confirmExport,
  cancelExport,
} = useLedgerExport()

const validationTone = computed(() => {
  if (!ledgerSummary.value.documentCount) return 'idle'
  return ledgerSummary.value.issueCount === 0 ? 'ok' : 'warn'
})

const validationText = computed(() => {
  const summary = ledgerSummary.value
  if (!summary.documentCount) {
    return summary.archivedCount
      ? `暂无在册单据，已归档 ${summary.archivedCount} 张`
      : '暂无单据，等待识别'
  }
  if (summary.issueCount === 0) return '校验通过，可保存核算并导出'
  const parts: string[] = []
  if (summary.diffPendingCount > 0) parts.push(`${summary.diffPendingCount} 处差异待确认`)
  if (summary.missingCount > 0) parts.push(`${summary.missingCount} 项必填为空`)
  if (summary.duplicateCount > 0) parts.push(`${summary.duplicateCount} 张疑似重复待确认`)
  return `校验提示：${parts.join(' / ')}`
})

const saving = ref(false)

const saveStateText = computed(() => {
  if (ledgerSaveError.value) return `数据库同步失败：${ledgerSaveError.value}`
  if (saving.value) return '正在保存到数据库…'
  if (draftSavedAt.value) return `已保存到数据库 ${draftSavedAt.value}`
  return '修改后自动保存到数据库'
})

function openEngineSettings(): void {
  activePage.value = 'engines'
}

async function handleEngineChange(id: string): Promise<void> {
  if (!id || id === activeEngineId.value) return
  try {
    await setActiveEngine(id)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function handleSave(): Promise<void> {
  if (saving.value) return
  const scope =
    workbenchView.value === 'review' && selectedDocId.value ? selectedDocId.value : 'all'
  saving.value = true
  try {
    const result = await saveCalculated(scope)
    if (result.ok) ElMessage.success(result.message)
    else ElMessage.warning(result.message)
  } catch (error) {
    ElMessage.error(`保存失败：${errorMessage(error)}`)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="workbench">
    <OperationBar
      :pending="pendingImages"
      :engines="engines"
      :active-engine-id="activeEngineId"
      :recognizing="recognizing"
      :cancelling="cancelling"
      :progress-done="progressDone"
      :progress-total="progressTotal"
      @change-engine="handleEngineChange"
      @manage-engines="openEngineSettings"
      @add-files="addFiles"
      @remove-pending="removePending"
      @clear-pending="clearPending"
      @start-recognize="startRecognition"
      @cancel-recognize="cancelRecognition"
      @retry-pending="retryPending"
    />

    <div class="action-bar">
      <div class="view-switch" role="tablist" aria-label="工作台视图">
        <button
          class="view-tab"
          :class="{ active: workbenchView === 'ledger' }"
          type="button"
          role="tab"
          :aria-selected="workbenchView === 'ledger'"
          @click="workbenchView = 'ledger'"
        >
          总台账
          <span class="default-tag">默认</span>
        </button>
        <button
          class="view-tab"
          :class="{ active: workbenchView === 'review' }"
          type="button"
          role="tab"
          :aria-selected="workbenchView === 'review'"
          @click="workbenchView = 'review'"
        >
          单图校对
        </button>
      </div>

      <div class="validation-pill" :class="validationTone">
        <span class="pill-dot"></span>
        <span>{{ validationText }}</span>
      </div>

      <div class="action-right">
        <span class="save-state" :class="{ error: !!ledgerSaveError }">{{ saveStateText }}</span>
        <el-button :disabled="!activeDocuments.length || saving" @click="handleSave">
          {{ saving ? '保存中…' : '保存核算' }}
        </el-button>
        <el-button type="primary" :disabled="!activeDocuments.length" @click="requestExport">
          导出总台账 xlsx
        </el-button>
      </div>
    </div>

    <div v-if="showWarning" class="export-warning">
      <div class="warning-text">
        <strong>导出前检查：</strong>{{ warningScopeText }}还有 {{ warningIssueText }}，导出的 xlsx
        仍会保留当前草稿内容。是否继续导出？
      </div>
      <div class="warning-actions">
        <el-button size="small" @click="cancelExport">先处理校验问题</el-button>
        <el-button size="small" type="warning" @click="confirmExport">仍然导出</el-button>
      </div>
    </div>

    <div class="workbench-body">
      <LedgerView v-if="workbenchView === 'ledger'" @export-company="requestExportCompany" />
      <SingleReviewView v-else />
    </div>
  </div>
</template>

<style scoped>
.workbench {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 18px 16px;
}

.action-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.view-switch {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border-radius: 10px;
  background: #e9eef7;
}

.view-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 0;
  border-radius: 8px;
  padding: 6px 14px;
  background: transparent;
  color: var(--ink-2);
  font-size: 13px;
  font-weight: 600;
  transition: all 0.15s ease;
}

.view-tab.active {
  background: #ffffff;
  color: var(--blue);
  box-shadow: 0 1px 4px rgba(23, 43, 84, 0.12);
}

.default-tag {
  padding: 1px 5px;
  border-radius: 999px;
  background: var(--blue-soft);
  color: var(--blue);
  font-size: 10px;
  font-weight: 600;
  line-height: 1.4;
}

.view-tab:not(.active) .default-tag {
  background: rgba(255, 255, 255, 0.72);
  color: var(--ink-3);
}

.validation-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: 4px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

.validation-pill.ok {
  background: var(--ok-soft);
  color: var(--ok);
}

.validation-pill.warn {
  background: var(--warn-soft);
  color: var(--warn);
}

.validation-pill.idle {
  background: #eef2f8;
  color: var(--ink-2);
}

.pill-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex-shrink: 0;
}

.action-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}

.save-state {
  margin-right: 4px;
  font-size: 12px;
  color: var(--ink-3);
  white-space: nowrap;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.save-state.error {
  color: var(--danger);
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

.workbench-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

@media (max-width: 1180px) {
  .save-state {
    display: none;
  }
}
</style>
