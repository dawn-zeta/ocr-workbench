<script setup lang="ts">
import { onMounted } from 'vue'
import AppHeader from '@/components/AppHeader.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import StatsView from '@/views/StatsView.vue'
import EngineSettingsView from '@/views/EngineSettingsView.vue'
import { loadEngines } from '@/store/engines'
import {
  activePage,
  ledgerError,
  ledgerLoaded,
  ledgerLoading,
  loadLedger,
} from '@/store/ledger'

onMounted(() => {
  void loadEngines().catch(() => {})
  void loadLedger().catch(() => {})
})

async function retryLoad(): Promise<void> {
  try {
    await loadLedger()
  } catch {
    // 错误信息已写入 ledgerError
  }
}
</script>

<template>
  <div class="app-shell">
    <AppHeader />
    <main class="app-main">
      <EngineSettingsView v-if="activePage === 'engines'" />
      <div v-else-if="!ledgerLoaded" class="ledger-gate">
        <div v-if="ledgerError && !ledgerLoading" class="gate-card">
          <div class="gate-title">无法从数据库加载单据台账</div>
          <div class="gate-desc">{{ ledgerError }}</div>
          <div class="gate-hint">
            页面不会使用浏览器本地缓存或示例数据替代数据库内容，请确认后端服务已启动并连接数据库后重试。
          </div>
          <el-button type="primary" @click="retryLoad">重新加载</el-button>
        </div>
        <div v-else class="gate-card">
          <div class="gate-title">正在从数据库加载单据台账…</div>
          <div class="gate-desc">请稍候，加载完成后将展示数据库中的最新单据与归档设置。</div>
        </div>
      </div>
      <WorkbenchView v-else-if="activePage === 'workbench'" />
      <StatsView v-else />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.app-main {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.ledger-gate {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}

.gate-card {
  width: min(520px, 100%);
  padding: 28px 30px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #ffffff;
  box-shadow: var(--shadow);
  text-align: center;
}

.gate-title {
  font-size: 17px;
  font-weight: 700;
  color: var(--ink);
}

.gate-desc {
  margin-top: 10px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink-2);
  word-break: break-word;
}

.gate-hint {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
}

.gate-card .el-button {
  margin-top: 18px;
}
</style>
