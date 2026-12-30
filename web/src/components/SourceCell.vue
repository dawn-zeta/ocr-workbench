<script setup lang="ts">
import type { LedgerDocument } from '@/types/ledger'

defineProps<{
  doc: LedgerDocument
}>()

defineEmits<{
  (e: 'open', id: string): void
}>()
</script>

<template>
  <div class="source-cell-inner">
    <button
      class="source-thumb"
      type="button"
      title="点击查看原图并进入单图校对"
      @click="$emit('open', doc.id)"
    >
      <img :src="doc.imageUrl" :alt="doc.sourceLabel" />
    </button>
    <div class="source-label">{{ doc.sourceLabel }}</div>
    <div class="source-name" :title="doc.filename">{{ doc.filename }}</div>
    <button class="link-btn" type="button" @click="$emit('open', doc.id)">查看原图</button>
  </div>
</template>

<style scoped>
.source-cell-inner {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  min-width: 0;
  width: 100%;
}

.source-thumb {
  width: 68px;
  height: 50px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 7px;
  overflow: hidden;
  background: #eef2f8;
  flex-shrink: 0;
}

.source-thumb:hover {
  border-color: var(--blue);
  box-shadow: 0 0 0 2px rgba(47, 107, 255, 0.14);
}

.source-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.source-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--ink);
  line-height: 1.3;
}

.source-name {
  max-width: 100%;
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
