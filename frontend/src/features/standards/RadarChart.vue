<script setup lang="ts">
// The radar: one ring per status, innermost first, one sector per element type
// or category, and a dot per standard that links to its element.
//
// Hand-drawn SVG over `lib/radarLayout.ts`. The ring, the sector and the colour
// level of a dot are the server's (docs/adr/0085); the colour is never the only
// sign — the ring is printed on its axis and every dot carries a title.
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import { layoutRadar, wedgePath } from '../../lib/radarLayout'
import { swatchOf } from '../dashboard/presentation'
import { statusLabel } from './labels'
import type { RadarRead } from './useRadar'

const props = defineProps<{ radar: RadarRead; sectorLabel: (key: string, kind: string) => string }>()
const router = useRouter()

const layout = computed(() => layoutRadar(props.radar))
const byId = computed(() => new Map(props.radar.blips.map((blip) => [blip.element_id, blip])))
const kinds = computed(() => new Map(props.radar.sectors.map((s) => [s.key, s.kind])))

function hrefOf(id: string): string {
  return router.resolve({ path: '/elements', query: { element: id } }).href
}

function go(event: MouseEvent, id: string): void {
  event.preventDefault()
  void router.push(hrefOf(id))
}
</script>

<template>
  <figure class="radar">
    <svg role="img" aria-label="Radar technologique" :viewBox="layout.viewBox" :width="layout.width" :height="layout.height">
      <template v-for="(ring, index) in layout.rings" :key="ring.key">
        <path
          :d="wedgePath(layout.cx, layout.cy, ring.inner, ring.outer, 0, 2 * Math.PI)"
          :class="['radar__ring', index % 2 === 0 ? 'radar__ring--even' : 'radar__ring--odd']"
          fill-rule="evenodd"
        />
        <text :x="layout.cx + 4" :y="layout.cy - ring.outer + 14" class="radar__ring-label">
          {{ statusLabel(ring.key) }}
        </text>
      </template>
      <line
        v-for="sector in layout.rings.length ? layout.sectors : []"
        :key="`l-${sector.key}`"
        :x1="layout.cx"
        :y1="layout.cy"
        :x2="layout.cx + layout.radius * Math.cos(sector.start)"
        :y2="layout.cy + layout.radius * Math.sin(sector.start)"
        class="radar__axis"
      />
      <a
        v-for="blip in layout.blips"
        :key="blip.id"
        :href="hrefOf(blip.id)"
        class="radar__blip"
        @click="go($event, blip.id)"
      >
        <title>
          {{ byId.get(blip.id)?.name }} — {{ statusLabel(byId.get(blip.id)?.status ?? '') }}
          ({{ sectorLabel(byId.get(blip.id)?.sector ?? '', kinds.get(byId.get(blip.id)?.sector ?? '') ?? '') }})
        </title>
        <circle
          :cx="blip.x"
          :cy="blip.y"
          r="7"
          :fill="swatchOf(byId.get(blip.id)?.level ?? null).fill"
          class="radar__dot"
        />
      </a>
    </svg>
    <figcaption>
      <ul class="radar__legend" aria-label="Secteurs">
        <li v-for="sector in radar.sectors" :key="sector.key">{{ sectorLabel(sector.key, sector.kind) }}</li>
      </ul>
    </figcaption>
  </figure>
</template>

<style scoped>
.radar svg {
  max-width: 100%;
  height: auto;
}
.radar__ring--even {
  fill: #f1f0f3;
}
.radar__ring--odd {
  fill: #e6e3ea;
}
.radar__ring-label {
  font-size: 11px;
  fill: #24202b;
}
.radar__axis {
  stroke: #9a93a6;
  stroke-width: 1;
}
.radar__dot {
  stroke: #1f5496;
  stroke-width: 1.5;
}
.radar__blip:focus-visible .radar__dot {
  stroke-width: 3;
}
.radar__legend {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  list-style: none;
  padding: 0;
}
</style>
