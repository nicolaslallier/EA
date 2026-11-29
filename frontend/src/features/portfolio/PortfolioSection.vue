<script setup lang="ts">
// The `/analyse/portefeuille` section: the application portfolio on the TIME
// grid. The server computes each application's quadrant from `business_fit` and
// `technical_fit`, and says when the decision written in `time_decision` is not
// that quadrant (docs/adr/0085). The scope and the open square (`?case=`) live
// in the URL.
import { computed, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import ScopePicker from '../../components/ScopePicker.vue'
import { scopeOf, scopeParams, scopeValue } from '../../lib/analysisScope'
import { QUADRANT_LABELS, quadrantLabel } from './labels'
import QuadrantChart from './QuadrantChart.vue'
import { usePortfolio, type Quadrant } from './usePortfolio'

const route = useRoute()
const router = useRouter()
const { portfolio, status, error, load } = usePortfolio()

const scope = computed(() => scopeOf(route.query))
// Primitives, so opening a square (`?case=`) or `?asof=` does not ask again.
watch(
  [() => scope.value.package_id, () => scope.value.query_id],
  () => load(scope.value),
  { immediate: true },
)

const opened = computed(() => (typeof route.query.case === 'string' ? route.query.case : ''))

function choose(value: string): void {
  void router.replace({ query: { ...route.query, ...scopeParams(value), case: undefined } })
}

function open(key: string): void {
  void router.replace({ query: { ...route.query, case: key === opened.value ? undefined : key } })
}

const byId = computed(() => new Map((portfolio.value?.applications ?? []).map((a) => [a.element_id, a])))
const openedCell = computed(() =>
  (portfolio.value?.cells ?? []).find((c) => `${c.business_fit}-${c.technical_fit}` === opened.value),
)
const openedApplications = computed(() =>
  (openedCell.value?.application_ids ?? []).flatMap((id) => {
    const found = byId.value.get(id)
    return found ? [found] : []
  }),
)
const quadrants = Object.keys(QUADRANT_LABELS) as Quadrant[]
</script>

<template>
  <section class="section" aria-labelledby="portfolio-title">
    <header>
      <h2 id="portfolio-title">Portefeuille applicatif (TIME)</h2>
      <p class="hint">
        Adéquation métier et technique de 1 à 5 (<code>business_fit</code>, <code>technical_fit</code>) :
        Tolérer, Investir, Migrer, Éliminer.
      </p>
    </header>

    <form class="controls" aria-label="Périmètre du portefeuille" @submit.prevent>
      <ScopePicker id="portfolio-scope" :value="scopeValue(route.query)" @change="choose" />
    </form>

    <p v-if="status === 'error'" class="banner banner--error" role="alert">{{ error }}</p>
    <p v-else-if="status === 'loading' && !portfolio" class="hint">Calcul en cours…</p>

    <template v-if="portfolio">
      <ul class="tiles" aria-label="Quadrants">
        <li class="tile"><strong>{{ portfolio.total }} applications</strong></li>
        <li v-for="q in quadrants" :key="q" class="tile">
          <span>{{ QUADRANT_LABELS[q] }}</span>
          <strong>{{ portfolio.quadrants[q] ?? 0 }}</strong>
        </li>
        <li class="tile"><span>Non notées</span><strong>{{ portfolio.unscored }}</strong></li>
      </ul>
      <p v-if="portfolio.diverging > 0" class="banner" role="status">
        {{ portfolio.diverging }} décision{{ portfolio.diverging > 1 ? 's' : '' }} TIME diffère{{ portfolio.diverging > 1 ? 'nt' : '' }}
        du quadrant calculé.
      </p>

      <QuadrantChart :cells="portfolio.cells" :threshold="portfolio.threshold" :opened="opened" @open="open" />

      <section v-if="openedCell" aria-live="polite" class="opened">
        <h3>
          Métier {{ openedCell.business_fit }}, technique {{ openedCell.technical_fit }} —
          {{ quadrantLabel(openedCell.quadrant) }}
        </h3>
        <p v-if="openedApplications.length === 0" class="hint">Aucune application dans cette case.</p>
        <ul v-else aria-label="Applications de la case">
          <li v-for="app in openedApplications" :key="app.element_id">
            <RouterLink :to="{ path: '/elements', query: { element: app.element_id } }">{{ app.name }}</RouterLink>
          </li>
        </ul>
      </section>

      <table class="table">
        <caption>Les applications</caption>
        <thead>
          <tr>
            <th scope="col">Application</th>
            <th scope="col">Métier</th>
            <th scope="col">Technique</th>
            <th scope="col">Quadrant</th>
            <th scope="col">Décision</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="app in portfolio.applications" :key="app.element_id">
            <td>
              <RouterLink :to="{ path: '/elements', query: { element: app.element_id } }">{{ app.name }}</RouterLink>
            </td>
            <td>{{ app.business_fit ?? '—' }}</td>
            <td>{{ app.technical_fit ?? '—' }}</td>
            <td>{{ quadrantLabel(app.quadrant) }}</td>
            <td>
              {{ quadrantLabel(app.decision) }}
              <strong v-if="app.diverges" class="diverges">(diverge du quadrant)</strong>
              <span v-if="app.unreadable.length > 0" class="diverges">illisible : {{ app.unreadable.join(', ') }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </template>
  </section>
</template>

<style scoped>
.tiles {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  list-style: none;
  padding: 0;
}
.tile {
  display: flex;
  flex-direction: column;
  min-width: 7rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--border, #c9c4d1);
  border-radius: 6px;
}
.diverges {
  margin-left: 0.5rem;
  color: var(--danger, #b3261e);
}
</style>
