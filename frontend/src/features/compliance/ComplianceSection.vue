<script setup lang="ts">
// Compliance governance (docs/adr/0086, 0087): the reviews, the dispensation
// register, the architecture contracts and the phase H change requests.
//
// The tab, the item open and the filter are in the URL (`?tab=`, `?review=`,
// `?dispensation=`, `?request=`, `?etat=`): a question one shares and walks
// back. An unsaved form stays in a `ref`. The API decides who may do what;
// this screen only hides what the caller cannot do.
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { messageOf } from '../../lib/api'
import { useMe } from '../../lib/me'
import ChangeRequestList, { type ChangeGesture } from './ChangeRequestList.vue'
import {
  CHANGE_STATE_LABELS,
  DISPENSATION_STATE_LABELS,
  REVIEW_STATE_LABELS,
  TABS,
  isTab,
  type ChangeRequestState,
  type DispensationDecision,
  type ReviewAction,
  type ReviewState,
  type Tab,
} from './complianceLabels'
import ContractList from './ContractList.vue'
import DispensationRegister from './DispensationRegister.vue'
import ReviewSheet from './ReviewSheet.vue'
import { useChangeRequests, type ChangeRequest } from './useChangeRequests'
import { useContracts } from './useContracts'
import { useDispensations, type Dispensation, type RegisterFilter } from './useDispensations'
import { useGovernanceCatalogue } from './useGovernanceCatalogue'
import { useReviews } from './useReviews'

const route = useRoute()
const router = useRouter()
const { canWrite } = useMe()

function param(name: string): string {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

const tab = computed<Tab>(() => (isTab(route.query.tab) ? route.query.tab : 'revues'))
const filter = computed(() => param('etat'))

function show(next: Tab): void {
  void router.push({ query: { tab: next } })
}

function filterBy(value: string): void {
  void router.replace({ query: { ...route.query, etat: value || undefined } })
}

const reviews = useReviews()
const register = useDispensations()
const contracts = useContracts()
const changes = useChangeRequests()
const catalogue = useGovernanceCatalogue()
void catalogue.load()
const limits = computed(() => catalogue.limits.value ?? undefined)

/** « N sur total » when the API holds more than the one page drawn (review M3). */
const truncation = computed(() => {
  const [shown, total] =
    tab.value === 'revues'
      ? [reviews.reviews.value.length, reviews.total.value]
      : tab.value === 'derogations'
        ? [register.dispensations.value.length, register.total.value]
        : tab.value === 'contrats'
          ? [contracts.contracts.value.length, contracts.total.value]
          : [changes.requests.value.length, changes.total.value]
  return total > shown ? `${shown} sur ${total} affichés : filtrez pour voir les autres.` : ''
})

function reviewState(value: string): ReviewState | undefined {
  return Object.hasOwn(REVIEW_STATE_LABELS, value) ? (value as ReviewState) : undefined
}

function registerFilter(value: string): RegisterFilter {
  return value === 'expired' || Object.hasOwn(DISPENSATION_STATE_LABELS, value)
    ? (value as RegisterFilter)
    : ''
}

function changeState(value: string): ChangeRequestState | undefined {
  return Object.hasOwn(CHANGE_STATE_LABELS, value) ? (value as ChangeRequestState) : undefined
}

watch(
  [tab, filter],
  ([current, etat]) => {
    if (current === 'revues') void reviews.load(reviewState(etat))
    if (current === 'derogations') void register.load(registerFilter(etat))
    if (current === 'contrats') void contracts.load()
    if (current === 'demandes') void changes.load(changeState(etat))
  },
  { immediate: true },
)

const openReview = computed(() => (tab.value === 'revues' ? param('review') : ''))
watch(
  openReview,
  (id) => {
    if (id) {
      void reviews.open(id)
    } else {
      reviews.close()
    }
  },
  { immediate: true },
)

const filters = computed<Record<string, string>>(() => {
  if (tab.value === 'revues') return { ...REVIEW_STATE_LABELS }
  if (tab.value === 'derogations') return { ...DISPENSATION_STATE_LABELS, expired: 'Expirées' }
  if (tab.value === 'demandes') return { ...CHANGE_STATE_LABELS }
  return {}
})

type Done = (failure: unknown) => void

async function settle(done: Done, write: () => Promise<unknown>): Promise<void> {
  try {
    await write()
    done(null)
  } catch (caught) {
    done(caught)
  }
}

function moveReview(action: ReviewAction, note: string, done: Done): void {
  const current = reviews.review.value
  if (!current) return
  void settle(done, async () => {
    await reviews.move(current, action, note)
    void reviews.load(reviewState(filter.value))
  })
}

function decide(item: Dispensation, decision: DispensationDecision, note: string, done: Done) {
  void settle(done, async () => {
    await register.decide(item, decision, note)
    void register.load(registerFilter(filter.value))
  })
}

function act(item: ChangeRequest, gesture: ChangeGesture, done: Done): void {
  void settle(done, () => {
    if (gesture.action === 'assess') {
      return changes.assess(item, gesture.classification, gesture.assessment)
    }
    if (gesture.action === 'close') {
      return changes.close(item)
    }
    return changes.decide(item, gesture.action, gesture.note)
  })
}

function select(name: 'dispensation' | 'request', id: string): void {
  void router.push({ query: { ...route.query, [name]: id } })
}

// --- A new change request ----------------------------------------------------
const title = ref('')
const description = ref('')
const busy = ref(false)
const failure = ref('')

async function submit(): Promise<void> {
  busy.value = true
  failure.value = ''
  try {
    const made = await changes.submit(title.value, description.value)
    title.value = ''
    description.value = ''
    select('request', made.id)
  } catch (caught) {
    failure.value = messageOf(caught)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section aria-labelledby="compliance-title">
    <h2 id="compliance-title">Conformité</h2>
    <p class="lead">
      La gouvernance de l’architecture : revues de conformité aux six niveaux de TOGAF, registre des
      dérogations, contrats d’architecture et demandes de changement de la phase H.
    </p>

    <div role="tablist" aria-label="Volet de la conformité">
      <button
        v-for="(label, id) in TABS"
        :key="id"
        type="button"
        role="tab"
        :aria-selected="tab === id"
        @click="show(id)"
      >
        {{ label }}
      </button>
    </div>

    <label v-if="Object.keys(filters).length > 0" class="filter">
      État
      <select :value="filter" @change="filterBy(($event.target as HTMLSelectElement).value)">
        <option value="">Tous</option>
        <option v-for="(label, value) in filters" :key="value" :value="value">
          {{ label }}
        </option>
      </select>
    </label>

    <p v-if="truncation" role="note" class="truncated">{{ truncation }}</p>

    <div v-if="tab === 'revues'" role="tabpanel" aria-label="Revues">
      <p v-if="reviews.status.value === 'loading'" role="status">Chargement…</p>
      <p v-else-if="reviews.error.value" role="alert">
        {{ reviews.error.value }}
      </p>
      <p v-else-if="reviews.reviews.value.length === 0">Aucune revue de conformité.</p>
      <ul v-else>
        <li v-for="item in reviews.reviews.value" :key="item.id">
          <RouterLink :to="{ query: { tab: 'revues', review: item.id } }">{{
            item.title
          }}</RouterLink>
          <span> · {{ REVIEW_STATE_LABELS[item.state] }}</span>
          <span v-if="item.subject_name"> · {{ item.subject_name }}</span>
          <span v-else-if="item.engagement_name"> · {{ item.engagement_name }}</span>
          <span> · {{ item.criteria }} critère(s)</span>
        </li>
      </ul>
      <p v-if="openReview && reviews.reviewStatus.value === 'loading'" role="status">Chargement…</p>
      <p v-else-if="openReview && reviews.reviewError.value" role="alert">
        {{ reviews.reviewError.value }}
      </p>
      <ReviewSheet
        v-if="reviews.review.value"
        :review="reviews.review.value"
        :limits="limits"
        @move="moveReview"
      />
    </div>

    <div v-else-if="tab === 'derogations'" role="tabpanel" aria-label="Dérogations">
      <p v-if="register.status.value === 'loading'" role="status">Chargement…</p>
      <p v-else-if="register.error.value" role="alert">
        {{ register.error.value }}
      </p>
      <DispensationRegister
        v-else
        :dispensations="register.dispensations.value"
        :limits="limits"
        :selected="param('dispensation')"
        @select="(id) => select('dispensation', id)"
        @decide="decide"
      />
    </div>

    <div v-else-if="tab === 'contrats'" role="tabpanel" aria-label="Contrats">
      <p v-if="contracts.status.value === 'loading'" role="status">Chargement…</p>
      <p v-else-if="contracts.error.value" role="alert">
        {{ contracts.error.value }}
      </p>
      <ContractList v-else :contracts="contracts.contracts.value" />
    </div>

    <div v-else role="tabpanel" aria-label="Demandes de changement">
      <form v-if="canWrite" aria-label="Nouvelle demande de changement" @submit.prevent="submit">
        <label>
          Titre
          <input v-model="title" required :maxlength="limits?.change_title" />
        </label>
        <label>
          Description
          <textarea v-model="description" :maxlength="limits?.change_description" rows="2" />
        </label>
        <button type="submit" :disabled="busy || !title.trim()">Soumettre la demande</button>
        <p v-if="failure" role="alert">{{ failure }}</p>
      </form>
      <p v-if="changes.status.value === 'loading'" role="status">Chargement…</p>
      <p v-else-if="changes.error.value" role="alert">
        {{ changes.error.value }}
      </p>
      <ChangeRequestList
        v-else
        :requests="changes.requests.value"
        :limits="limits"
        :selected="param('request')"
        @select="(id) => select('request', id)"
        @act="act"
      />
    </div>
  </section>
</template>

<style scoped>
.lead {
  color: var(--muted, #666);
}
[role='tablist'] {
  display: flex;
  gap: 0.25rem;
  margin: 1rem 0;
}
[role='tab'][aria-selected='true'] {
  font-weight: bold;
  border-bottom: 2px solid currentColor;
}
.truncated {
  font-style: italic;
}
.filter,
form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
  margin: 0.5rem 0;
}
</style>
