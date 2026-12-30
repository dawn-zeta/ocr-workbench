<script setup lang="ts">
import { computed } from 'vue'
import {
  ENGINE_PROVIDER_LABELS,
  activeEngine,
  enabledEngines,
  engineStatusOf,
  engines,
  enginesError,
  enginesLoaded,
  enginesLoading,
} from '@/store/engines'
import { activePage } from '@/store/ledger'

const activeEngineName = computed(() => {
  const engine = activeEngine.value
  if (engine) return engine.name
  if (enginesLoading.value && !enginesLoaded.value) return '加载中…'
  if (enginesError.value && !enginesLoaded.value) return '后端未连接'
  return '未配置引擎'
})

const engineStatus = computed(() => {
  const engine = activeEngine.value
  if (!engine) {
    if (enginesLoading.value && !enginesLoaded.value) {
      return {
        text: '加载中',
        tone: 'idle' as const,
        ready: false,
        hint: '正在从后端加载引擎配置',
      }
    }
    if (enginesError.value && !enginesLoaded.value) {
      return {
        text: '后端未连接',
        tone: 'warn' as const,
        ready: false,
        hint: enginesError.value,
      }
    }
    return {
      text: '未配置',
      tone: 'idle' as const,
      ready: false,
      hint: '尚未添加识别引擎',
    }
  }
  return engineStatusOf(engine)
})

const activeEngineTitle = computed(() => {
  const engine = activeEngine.value
  if (!engine) {
    if (enginesLoading.value && !enginesLoaded.value) return '正在从后端加载引擎配置'
    if (enginesError.value && !enginesLoaded.value) {
      return `无法连接后端引擎接口：${enginesError.value}`
    }
    return '尚未配置识别引擎，请前往引擎设置'
  }
  const status = engineStatusOf(engine)
  return [
    `当前引擎：${engine.name}`,
    `类型：${ENGINE_PROVIDER_LABELS[engine.provider]} · 模型：${engine.model || '未填写'}`,
    `状态：${status.text}（${status.hint}）`,
  ].join('\n')
})

const engineCountTitle = computed(() => {
  if (!enginesLoaded.value) {
    if (enginesLoading.value) return '正在从后端加载引擎配置'
    if (enginesError.value) return `后端连接失败：${enginesError.value}`
  }
  return `已启用 ${enabledEngines.value.length} 个，共 ${engines.value.length} 个识别引擎`
})
</script>

<template>
  <header class="app-header">
    <div class="brand">
      <div class="brand-mark">OCR</div>
      <div class="brand-text">
        <div class="brand-title">单据识别核算工作台</div>
        <div class="brand-sub">多引擎可配置 · 人工校对与税费核算</div>
      </div>
    </div>

    <nav class="main-nav" aria-label="主导航">
      <button
        class="nav-item"
        :class="{ active: activePage === 'workbench' }"
        type="button"
        @click="activePage = 'workbench'"
      >
        工作台
      </button>
      <button
        class="nav-item"
        :class="{ active: activePage === 'stats' }"
        type="button"
        @click="activePage = 'stats'"
      >
        数据概览
      </button>
      <button
        class="nav-item"
        :class="{ active: activePage === 'engines' }"
        type="button"
        @click="activePage = 'engines'"
      >
        引擎设置
      </button>
    </nav>

    <div class="model-status">
      <div class="status-pill" :class="engineStatus.tone" :title="activeEngineTitle">
        <span class="dot"></span>
        <span class="status-label">当前引擎</span>
        <span class="status-value engine-name">
          {{ activeEngineName }}
        </span>
      </div>
      <div class="status-pill" :class="engineStatus.tone" :title="engineCountTitle">
        <span class="dot"></span>
        <span class="status-label">引擎状态</span>
        <span class="status-value">{{ engineStatus.text }}</span>
      </div>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  height: 60px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 0 22px;
  background: #ffffff;
  border-bottom: 1px solid var(--line);
  z-index: 20;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.brand-mark {
  width: 38px;
  height: 38px;
  border-radius: 11px;
  background: linear-gradient(135deg, #2f6bff, #1b46c9);
  color: #fff;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.5px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4px 10px rgba(47, 107, 255, 0.28);
  flex-shrink: 0;
}

.brand-text {
  min-width: 0;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.3;
  white-space: nowrap;
}

.brand-sub {
  font-size: 11px;
  color: var(--ink-3);
  margin-top: 2px;
  white-space: nowrap;
}

.main-nav {
  display: flex;
  gap: 4px;
  padding: 4px;
  border-radius: 10px;
  background: #f2f5fa;
  flex-shrink: 0;
}

.nav-item {
  border: 0;
  background: transparent;
  padding: 7px 18px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink-2);
  transition: all 0.15s ease;
}

.nav-item:hover {
  color: var(--ink);
}

.nav-item.active {
  background: #ffffff;
  color: var(--blue);
  box-shadow: 0 1px 4px rgba(23, 43, 84, 0.1);
}

.model-status {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.status-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  max-width: 280px;
  padding: 6px 11px;
  border-radius: 999px;
  font-size: 12px;
  border: 1px solid var(--line);
  background: #fafbfd;
  white-space: nowrap;
}

.status-pill .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}

.status-pill.ready .dot {
  background: #1eb875;
  box-shadow: 0 0 0 3px rgba(30, 184, 117, 0.14);
}

.status-pill.idle .dot,
.status-pill.warn .dot {
  background: #d99a3a;
  box-shadow: 0 0 0 3px rgba(217, 154, 58, 0.14);
}

.status-label {
  color: var(--ink-3);
  flex-shrink: 0;
}

.status-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--ink);
  font-weight: 600;
}

.status-value.engine-name {
  max-width: 160px;
}

@media (max-width: 1180px) {
  .brand-sub {
    display: none;
  }
}

@media (max-width: 980px) {
  .app-header {
    gap: 12px;
    padding: 0 14px;
  }

  .nav-item {
    padding: 7px 12px;
  }

  .status-label {
    display: none;
  }

  .status-value.engine-name {
    max-width: 112px;
  }

  .status-pill {
    max-width: 180px;
    padding: 5px 9px;
  }
}
</style>
