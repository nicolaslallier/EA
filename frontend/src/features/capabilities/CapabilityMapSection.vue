<script setup lang="ts">
// The `/analyse/capacites` section: capability-based planning as a map. Each
// capability carries `maturity_current` and `maturity_target` (0 to 5); the
// server builds the tree from composition and aggregation, computes the gap and
// the colour level (docs/adr/0085). The mode (`?vue=actuelle|cible|ecart`) and
// the scope (`?package=`, `?query=`) live in the URL.
import { computed, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import ScopePicker from '../../components/ScopePicker.vue'
import { scopeOf, scopeParams, scopeValue } from '../../lib/analysisScope'
import CapabilityMap from './CapabilityMap.vue'
import { MODES, type MapMode } from './presentation'
import { useCapabilityMap } from './useCapabilityMap'

const route = useRoute()
const router = useRouter()
const { map, status, error, load } = useCapabilityMap()

const scope = computed(() => scopeOf(route.query))
const mode = computed<MapMode>(() => {
  const asked = route.query.vue
  return MODES.some((m) => m.value === asked) ? (asked as MapMode) : 'actuelle'
})
// Primitives, so `?vue=` or `?asof=` changing leaves the scope's reading alone.
watch(
  [() => scope.value.package_id, () => scope.value.query_id],
  () => load(scope.value),
  { immediate: true },
)

function choose(value: string): void {
  void router.replace({ query: { ...route.query, ...scopeParams(value) } })
}

function show(value: MapMode): void {
  void router.replace({ query: { ...route.query, vue: value === 'actuelle' ? undefined : value } })
}

// The count is the server's; the nodes named are those whose gap it signed negative.
const regressions = computed(() => (map.value?.nodes ?? []).filter((n) => (n.gap ?? 0) < 0))
const unreadable = computed(() => (map.value?.nodes ?? []).filter((n) => n.unreadable.length > 0))
</script>

<template>
  <section class="section" aria-labelledby="capmap-title">
    <header>
      <h2 id="capmap-title">Carte de capacités</h2>
      <p class="hint">
        La maturité de chaque capacité, sur l'échelle du serveur, et l'écart à la cible
        (<code>maturity_current</code>, <code>maturity_target</code>).
      </p>
    </header>

    <form class="controls" aria-label="Carte de capacités" @submit.prevent>
      <ScopePicker id="capmap-scope" :value="scopeValue(route.query)" @change="choose" />
      <fieldset class="field">
        <legend>Affichage</legend>
        <label v-for="m in MODES" :key="m.value">
          <input type="radio" name="capmap-mode" :value="m.value" :checked="mode === m.value" @change="show(m.value)" />
          {{ m.label }}
        </label>
      </fieldset>
    </form>

    <p v-if="status === 'error'" class="banner banner--error" role="alert">{{ error }}</p>
    <p v-else-if="status === 'loading' && !map" class="hint">Calcul en cours…</p>

    <template v-if="map">
      <p class="hint" role="status">
        {{ map.total }} capacités — {{ map.assessed }} évaluées, {{ map.targeted }} avec une cible.
      </p>
      <div v-if="map.regressions > 0" class="banner" role="status">
        Cible inférieure à la maturité actuelle ({{ map.regressions }}) :
        <ul>
          <li v-for="node in regressions" :key="node.element_id">
            <RouterLink :to="{ path: '/elements', query: { element: node.element_id } }">{{ node.name }}</RouterLink>
            ({{ node.current }} → {{ node.target }})
          </li>
        </ul>
      </div>
      <div v-if="unreadable.length > 0" class="banner" role="status">
        Maturité illisible pour :
        <ul>
          <li v-for="node in unreadable" :key="node.element_id">
            <RouterLink :to="{ path: '/elements', query: { element: node.element_id } }">{{ node.name }}</RouterLink>
            ({{ node.unreadable.join(', ') }})
          </li>
        </ul>
      </div>
      <p v-if="map.nodes.length === 0" class="hint">Aucune capacité à dessiner.</p>
      <CapabilityMap v-else :nodes="map.nodes" :mode="mode" :max="map.maturity_max" />
    </template>
  </section>
</template>
