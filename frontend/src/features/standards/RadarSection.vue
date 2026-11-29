<script setup lang="ts">
// The `/analyse/radar-technologique` section: the Standards Information Base as a
// radar. A technology element carrying `standard_status` is a dot in the ring of
// its status (docs/adr/0085); what has no status is counted, what does not read
// is named, so nothing disappears in silence.
//
// The scope lives in the URL (`?package=` or `?query=`). Every ring, sector and
// colour is the server's; this screen places and translates.
import { computed, onMounted, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import ScopePicker from '../../components/ScopePicker.vue'
import { scopeOf, scopeParams, scopeValue } from '../../lib/analysisScope'
import { useMetamodel } from '../metamodel/useMetamodel'
import { statusLabel } from './labels'
import RadarChart from './RadarChart.vue'
import { useRadar, type RadarSectorRead } from './useRadar'

const route = useRoute()
const router = useRouter()
const metamodel = useMetamodel()
const { radar, status, error, load } = useRadar()

const scope = computed(() => scopeOf(route.query))
// Primitives: another key of the URL (`?asof=`) changing does not ask again.
watch(
  [() => scope.value.package_id, () => scope.value.query_id],
  () => load(scope.value),
  { immediate: true },
)
onMounted(() => metamodel.load())

function choose(value: string): void {
  void router.replace({ query: { ...route.query, ...scopeParams(value) } })
}

function sectorLabel(sector: RadarSectorRead | undefined): string {
  if (!sector) return ''
  return sector.kind === 'element_type' ? metamodel.labelOf(sector.name) : sector.name
}

const sectors = computed(() => new Map((radar.value?.sectors ?? []).map((s) => [s.key, s])))
</script>

<template>
  <section class="section" aria-labelledby="radar-title">
    <header>
      <h2 id="radar-title">Radar technologique</h2>
      <p class="hint">
        Les standards de la Standards Library, sur l'anneau de leur statut (<code>standard_status</code>).
      </p>
    </header>

    <form class="controls" aria-label="Périmètre du radar" @submit.prevent>
      <ScopePicker id="radar-scope" :value="scopeValue(route.query)" @change="choose" />
    </form>

    <p v-if="status === 'error'" class="banner banner--error" role="alert">{{ error }}</p>
    <p v-else-if="status === 'loading' && !radar" class="hint">Calcul en cours…</p>

    <template v-if="radar">
      <p class="hint" role="status">
        {{ radar.blips.length }} standard{{ radar.blips.length > 1 ? 's' : '' }} placés sur
        {{ radar.total }} éléments technologiques —
        {{ radar.unclassified }} sans statut.
      </p>
      <div v-if="radar.unreadable.length > 0" class="banner" role="status">
        Statut illisible pour :
        <ul>
          <li v-for="item in radar.unreadable" :key="item.element_id">
            <RouterLink :to="{ path: '/elements', query: { element: item.element_id } }">{{ item.name }}</RouterLink>
          </li>
        </ul>
      </div>
      <p v-if="radar.blips.length === 0" class="hint">Aucun standard à placer.</p>
      <template v-else>
        <RadarChart :radar="radar" :sector-label="sectorLabel" />
        <table class="table">
          <caption>Les standards, par secteur</caption>
          <thead>
            <tr><th scope="col">Standard</th><th scope="col">Secteur</th><th scope="col">Statut</th></tr>
          </thead>
          <tbody>
            <tr v-for="blip in radar.blips" :key="blip.element_id">
              <td>
                <RouterLink :to="{ path: '/elements', query: { element: blip.element_id } }">{{ blip.name }}</RouterLink>
              </td>
              <td>{{ sectorLabel(sectors.get(blip.sector)) }}</td>
              <td>{{ statusLabel(blip.status) }}</td>
            </tr>
          </tbody>
        </table>
      </template>
    </template>
  </section>
</template>
