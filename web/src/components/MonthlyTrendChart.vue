<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { centsToNumber } from '@/utils/money'

export interface MonthlyDatum {
  month: string
  amountCents: number
  taxCents: number
}

const props = defineProps<{
  data: MonthlyDatum[]
}>()

const chartEl = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function render(): void {
  if (!chart) return
  const labels = props.data.map((item) => `${Number(item.month.slice(5))}月`)
  const amounts = props.data.map((item) => centsToNumber(item.amountCents))
  const taxes = props.data.map((item) => centsToNumber(item.taxCents))

  chart.setOption(
    {
      animationDuration: 450,
      color: ['#2f6bff', '#e09a2b'],
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(20, 35, 63, 0.92)',
        borderWidth: 0,
        padding: [8, 12],
        textStyle: { color: '#ffffff', fontSize: 12 },
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(47, 107, 255, 0.06)' } },
        formatter: (params: unknown) => {
          const list = Array.isArray(params)
            ? (params as Array<{
                axisValue?: string
                seriesName?: string
                value?: number
                marker?: string
              }>)
            : []
          const title = list[0]?.axisValue ?? ''
          const rows = list
            .map(
              (item) =>
                `${item.marker ?? ''}${item.seriesName ?? ''}：¥${Number(item.value ?? 0).toFixed(2)}`,
            )
            .join('<br/>')
          return `${title}<br/>${rows}`
        },
      },
      legend: {
        top: 0,
        right: 0,
        itemWidth: 10,
        itemHeight: 10,
        itemGap: 16,
        textStyle: { color: '#5b6a82', fontSize: 12 },
        data: ['含税合计', '税额'],
      },
      grid: { left: 10, right: 16, top: 40, bottom: 4, containLabel: true },
      xAxis: {
        type: 'category',
        data: labels,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#dbe3ee' } },
        axisLabel: { color: '#7a869c', fontSize: 12, margin: 10 },
      },
      yAxis: [
        {
          type: 'value',
          name: '金额 / 元',
          nameTextStyle: { color: '#8b98ad', fontSize: 11, padding: [0, 0, 4, 0] },
          splitLine: { lineStyle: { color: '#edf1f7', type: 'dashed' } },
          axisLabel: {
            color: '#7a869c',
            fontSize: 11,
            formatter: (value: number) => `¥${value}`,
          },
        },
        {
          type: 'value',
          splitLine: { show: false },
          axisLabel: {
            color: '#7a869c',
            fontSize: 11,
            formatter: (value: number) => `¥${value}`,
          },
        },
      ],
      series: [
        {
          name: '含税合计',
          type: 'bar',
          barWidth: 28,
          data: amounts,
          itemStyle: {
            borderRadius: [6, 6, 0, 0],
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: '#5c8dff' },
              { offset: 1, color: '#2f6bff' },
            ]),
          },
        },
        {
          name: '税额',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbol: 'circle',
          symbolSize: 7,
          lineStyle: { width: 2.5, color: '#e09a2b' },
          itemStyle: { color: '#e09a2b', borderColor: '#ffffff', borderWidth: 2 },
          data: taxes,
        },
      ],
    },
    true,
  )
}

onMounted(() => {
  if (!chartEl.value) return
  chart = echarts.init(chartEl.value)
  render()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(chartEl.value)
})

watch(() => props.data, render, { deep: true })

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="chartEl" class="trend-chart"></div>
</template>

<style scoped>
.trend-chart {
  width: 100%;
  height: 100%;
  min-height: 280px;
}
</style>
