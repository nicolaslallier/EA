<script setup lang="ts">
// The capability map: boxes nested in their parent, tinted by the server's level
// for the mode shown — the current maturity, the target, or the gap between them
// (docs/adr/0085). The value is printed in each box: colour is never alone.
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import { layoutCapabilityMap } from '../../lib/capabilityMapLayout'
import { swatchOf } from '../dashboard/presentation'
import { levelOf, valueOf, type MapMode } from './presentation'
import type { CapabilityNodeRead } from './useCapabilityMap'

const props = defineProps<{ nodes: CapabilityNodeRead[]; mode: MapMode; max: number }>()
const router = useRouter()

const layout = computed(() => layoutCapabilityMap(props.nodes))
const byId = computed(() => new Map(props.nodes.map((node) => [node.element_id, node])))

function node(id: string): CapabilityNodeRead {
  return byId.value.get(id)!
}

function hrefOf(id: string): string {
  return router.resolve({ path: '/elements', query: { element: id } }).href
}

function go(event: MouseEvent, id: string): void {
  event.preventDefault()
  void router.push(hrefOf(id))
}
</script>

<template>
  <figure class="capmap">
    <svg role="img" aria-label="Carte de capacités" :viewBox="layout.viewBox" :width="layout.width" :height="layout.height">
      <a
        v-for="box in layout.boxes"
        :key="box.id"
        :href="hrefOf(box.id)"
        @click="go($event, box.id)"
      >
        <title>{{ node(box.id).name }} — {{ valueOf(node(box.id), mode, max) }}</title>
        <rect
          :x="box.x"
          :y="box.y"
          :width="box.width"
          :height="box.height"
          rx="4"
          :fill="swatchOf(levelOf(node(box.id), mode)).fill"
          :class="['capmap__box', { 'capmap__box--regression': (node(box.id).gap ?? 0) < 0 }]"
        />
        <text :x="box.x + 8" :y="box.y + 18" :fill="swatchOf(levelOf(node(box.id), mode)).ink" class="capmap__name">
          {{ node(box.id).name }}
        </text>
        <text
          :x="box.parent ? box.x + box.width - 8 : box.x + 8"
          :y="box.parent ? box.y + 18 : box.y + 40"
          :text-anchor="box.parent ? 'end' : 'start'"
          :fill="swatchOf(levelOf(node(box.id), mode)).ink"
          class="capmap__value"
        >
          {{ valueOf(node(box.id), mode, max) }}
        </text>
      </a>
    </svg>
  </figure>
</template>

<style scoped>
.capmap svg {
  max-width: 100%;
  height: auto;
}
.capmap__box {
  stroke: #7b7387;
  stroke-width: 1;
}
.capmap__box--regression {
  stroke: #b3261e;
  stroke-width: 2;
  stroke-dasharray: 4 2;
}
.capmap__name {
  font-size: 13px;
  font-weight: 600;
}
.capmap__value {
  font-size: 12px;
}
</style>
