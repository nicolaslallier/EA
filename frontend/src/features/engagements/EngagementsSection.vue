<script setup lang="ts">
// Les engagements ADM (docs/adr/0083) : la liste, la création d'un brouillon
// sur un package, et le tableau d'un engagement ouvert.
//
// L'engagement ouvert est dans l'URL (`?engagement=`) : une question qu'on
// partage et qu'on remonte avec « précédent ». L'API décide qui écrit ; ici on
// cache seulement ce que l'appelant ne peut pas faire.
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import type { components } from '../../api/schema'
import { api, messageOf, unwrap } from '../../lib/api'
import { useMe } from '../../lib/me'
import { useReport, type ReportFormat } from '../reports/useReport'
import { PHASE_SHORT, STATUS_LABELS, type DeliverableKind } from './admLabels'
import EngagementBoard from './EngagementBoard.vue'
import { useEngagements, type Engagement } from './useEngagements'

type Package = components['schemas']['PackageRead']

const route = useRoute()
const router = useRouter()
const { canWrite } = useMe()
const store = useEngagements()

const selected = computed(() => {
  const value = route.query.engagement
  return typeof value === 'string' ? value : ''
})

void store.load()

// --- Which template writes the document of which deliverable: the server's word
type Producer = { template: string; format: ReportFormat }
const reports = useReport()
void reports.load()
const producers = computed(() => {
  const found: Partial<Record<DeliverableKind, Producer>> = {}
  for (const template of reports.templatesFor('engagement')) {
    const kind = template.deliverable_kind
    if (kind && !found[kind]) {
      found[kind] = {
        template: template.id,
        format: template.formats.includes('pdf') ? 'pdf' : 'html',
      }
    }
  }
  return found
})

function documentOf(current: Engagement, kind: DeliverableKind, elementId: string) {
  const producer = producers.value[kind]
  return producer
    ? store.document(current, producer.template, producer.format, elementId)
    : Promise.resolve()
}
watch(
  selected,
  (id) => {
    if (id) {
      void store.open(id)
    } else {
      store.close()
    }
  },
  { immediate: true },
)

// --- A new draft -------------------------------------------------------------
const packages = ref<Package[]>([])
const name = ref('')
const scope = ref('')
const failure = ref('')
const busy = ref(false)

watch(
  canWrite,
  async (writer) => {
    if (writer && packages.value.length === 0) {
      try {
        packages.value = unwrap(await api.GET('/packages'))
      } catch (caught) {
        failure.value = messageOf(caught)
      }
    }
  },
  { immediate: true },
)

async function create(): Promise<void> {
  busy.value = true
  failure.value = ''
  try {
    const made = await store.create(name.value, scope.value)
    name.value = ''
    await router.push({ query: { engagement: made.id } })
  } catch (caught) {
    failure.value = messageOf(caught)
  } finally {
    busy.value = false
  }
}

// --- The board's gestures: each lands the answer, or hands the refusal back --
type Done = (failure: unknown) => void

async function settle(done: Done, write: (current: Engagement) => Promise<unknown>) {
  const current = store.board.value
  if (!current) {
    return
  }
  try {
    await write(current)
    done(null)
  } catch (caught) {
    done(caught)
  }
}
</script>

<template>
  <section aria-labelledby="engagements-title">
    <h2 id="engagements-title">Engagements ADM</h2>
    <p class="lead">
      Un projet d’architecture qui parcourt l’ADM de TOGAF : phase préliminaire, phases A à H,
      gestion des exigences au centre.
    </p>

    <p v-if="store.status.value === 'loading'" role="status">Chargement…</p>
    <p v-else-if="store.error.value" role="alert">{{ store.error.value }}</p>
    <p v-else-if="store.engagements.value.length === 0">Aucun engagement.</p>
    <ul v-else class="list">
      <li v-for="item in store.engagements.value" :key="item.id">
        <RouterLink :to="{ query: { engagement: item.id } }">{{ item.name }}</RouterLink>
        <span> · {{ STATUS_LABELS[item.status] }}</span>
        <span v-if="item.in_progress.length > 0">
          · en cours :
          {{ item.in_progress.map((phase) => PHASE_SHORT[phase]).join(', ') }}
        </span>
      </li>
    </ul>

    <form v-if="canWrite" aria-label="Nouvel engagement" @submit.prevent="create">
      <label>
        Nom
        <input v-model="name" required maxlength="200" />
      </label>
      <label>
        Périmètre (package)
        <select v-model="scope" required>
          <option value="" disabled>—</option>
          <option v-for="item in packages" :key="item.id" :value="item.id">
            {{ item.path }}
          </option>
        </select>
      </label>
      <button type="submit" :disabled="busy || !name.trim() || !scope">Créer le brouillon</button>
      <p v-if="failure" role="alert">{{ failure }}</p>
    </form>

    <p v-if="selected && store.boardStatus.value === 'loading'" role="status">Chargement…</p>
    <p v-else-if="selected && store.boardError.value" role="alert">
      {{ store.boardError.value }}
    </p>
    <EngagementBoard
      v-if="store.board.value"
      :board="store.board.value"
      :producers="producers"
      @move="(action, done) => settle(done, (current) => store.move(current, action))"
      @advance="
        (phase, action, done) => settle(done, (current) => store.advance(current, phase, action))
      "
      @link="(kind, id, done) => settle(done, (current) => store.link(current, kind, id))"
      @waive="(kind, reason, done) => settle(done, (current) => store.waive(current, kind, reason))"
      @unlink="(id, done) => settle(done, (current) => store.unlink(current, id))"
      @document="(kind, id, done) => settle(done, (current) => documentOf(current, kind, id))"
      @candidates="
        (kind, answer) => store.candidates(kind).then(answer, (caught: unknown) => answer(caught))
      "
    />
  </section>
</template>

<style scoped>
.lead {
  color: var(--muted, #666);
}
form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
  margin: 1rem 0;
}
</style>
