<script setup lang="ts">
import { computed } from 'vue'
import type { LedgerItem, LineCalc } from '@/types/ledger'
import { formatMoney, formatSignedYuan } from '@/utils/money'

const props = defineProps<{
  item: LedgerItem
  calc: LineCalc
}>()

defineEmits<{
  (e: 'confirm'): void
}>()

const hasMissing = computed(() => props.calc.missingFields.length > 0)
const hasDiff = computed(() => props.calc.diffCents !== null && props.calc.diffCents !== 0)
const isNormal = computed(() => !hasMissing.value && !hasDiff.value)
const recognizedText = computed(() => formatMoney(props.item.recognizedAmountCents ?? 0))
</script>

<template>
  <div class="line-validation">
    <span v-if="hasMissing" class="status-chip danger">缺：{{ calc.missingFields.join('、') }}</span>
    <template v-if="hasDiff">
      <template v-if="calc.diffPending">
        <span class="status-chip warn">差异 {{ formatSignedYuan(calc.diffCents ?? 0) }}</span>
        <button class="link-btn" type="button" @click="$emit('confirm')">确认差异</button>
        <span class="orig-text">原 ¥{{ recognizedText }}</span>
      </template>
      <span v-else class="status-chip subtle">已确认差异</span>
    </template>
    <span v-if="isNormal" class="status-chip ok">正常</span>
  </div>
</template>

<style scoped>
.line-validation {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 3px 6px;
}

.orig-text {
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
}
</style>
