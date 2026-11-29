<script setup lang="ts">
// The TIME grid: business fit up, technical fit right, one square per pair of
// scores with the number of applications scored so, tinted by the quadrant the
// server gave it, and the threshold line where the server put it (docs/adr/0085).
// A square is a button: it opens the list of its applications.
import { computed } from 'vue'

import { CELL, layoutQuadrant } from '../../lib/quadrantLayout'
import { QUADRANT_SWATCHES, quadrantLabel } from './labels'
import type { PortfolioCellRead } from './usePortfolio'

const props = defineProps<{ cells: PortfolioCellRead[]; threshold: number; opened: string }>()
const emit = defineEmits<{ open: [key: string] }>()

const layout = computed(() => layoutQuadrant(props.cells, props.threshold))

function keyOf(cell: PortfolioCellRead): string {
  return `${cell.business_fit}-${cell.technical_fit}`
}

function label(cell: PortfolioCellRead): string {
  const n = cell.application_ids.length
  return `Métier ${cell.business_fit}, technique ${cell.technical_fit} — ${quadrantLabel(cell.quadrant)} : ${n} application${n > 1 ? 's' : ''}`
}
</script>

<template>
  <figure class="quadrant">
    <svg role="img" aria-label="Grille TIME" :viewBox="layout.viewBox" :width="layout.width" :height="layout.height">
      <g
        v-for="cell in layout.cells"
        :key="keyOf(cell)"
        role="button"
        tabindex="0"
        :aria-label="label(cell)"
        :aria-pressed="opened === keyOf(cell)"
        class="quadrant__cell"
        @click="emit('open', keyOf(cell))"
        @keydown.enter.prevent="emit('open', keyOf(cell))"
        @keydown.space.prevent="emit('open', keyOf(cell))"
      >
        <title>{{ label(cell) }}</title>
        <rect
          :x="cell.x + 1"
          :y="cell.y + 1"
          :width="cell.size - 2"
          :height="cell.size - 2"
          :fill="QUADRANT_SWATCHES[cell.quadrant].fill"
          :class="{ 'quadrant__rect--open': opened === keyOf(cell) }"
          class="quadrant__rect"
        />
        <text
          :x="cell.x + cell.size / 2"
          :y="cell.y + cell.size / 2 + 6"
          text-anchor="middle"
          :fill="QUADRANT_SWATCHES[cell.quadrant].ink"
          class="quadrant__count"
        >
          {{ cell.application_ids.length || '' }}
        </text>
      </g>
      <line :x1="layout.threshold" :y1="layout.top" :x2="layout.threshold" :y2="layout.top + layout.side" class="quadrant__threshold" />
      <line
        :x1="layout.left"
        :y1="layout.top + layout.side - (layout.threshold - layout.left)"
        :x2="layout.left + layout.side"
        :y2="layout.top + layout.side - (layout.threshold - layout.left)"
        class="quadrant__threshold"
      />
      <text
        v-for="(score, index) in layout.scale"
        :key="`t-${score}`"
        :x="layout.left + index * CELL + CELL / 2"
        :y="layout.top + layout.side + 18"
        text-anchor="middle"
        class="quadrant__axis"
      >
        {{ score }}
      </text>
      <text
        v-for="(score, index) in layout.scale"
        :key="`b-${score}`"
        :x="layout.left - 10"
        :y="layout.top + (layout.scale.length - 1 - index) * CELL + CELL / 2 + 4"
        text-anchor="end"
        class="quadrant__axis"
      >
        {{ score }}
      </text>
      <text :x="layout.left + layout.side / 2" :y="layout.height - 8" text-anchor="middle" class="quadrant__axis">
        Adéquation technique
      </text>
      <text
        :x="14"
        :y="layout.top + layout.side / 2"
        text-anchor="middle"
        :transform="`rotate(-90 14 ${layout.top + layout.side / 2})`"
        class="quadrant__axis"
      >
        Adéquation métier
      </text>
    </svg>
  </figure>
</template>

<style scoped>
.quadrant svg {
  max-width: 100%;
  height: auto;
}
.quadrant__cell {
  cursor: pointer;
}
.quadrant__rect {
  stroke: #c9c4d1;
}
.quadrant__rect--open,
.quadrant__cell:focus-visible .quadrant__rect {
  stroke: #1f5496;
  stroke-width: 3;
}
.quadrant__count {
  font-size: 18px;
  font-weight: 600;
}
.quadrant__threshold {
  stroke: #24202b;
  stroke-width: 2;
  stroke-dasharray: 6 3;
}
.quadrant__axis {
  font-size: 12px;
  fill: var(--text, #24202b);
}
</style>
