<script setup lang="ts">
// The board of one engagement (docs/adr/0083): its phases, its deliverables,
// its people. One button per entry of `actions` the API sends, shown to whom
// the gesture belongs — an editor, or an approver when `needs_approver` — and,
// per deliverable, only the `actions` the API offers on it (link, waive). Nothing
// is decided here: a completion that waits for deliverables is refused by
// the API, and the refusal names them.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { messageOf } from '../../lib/api'
import { useMe } from '../../lib/me'
import ReportDialog from '../reports/ReportDialog.vue'
import {
  DELIVERABLE_LABELS,
  DELIVERABLE_STATE_LABELS,
  ENGAGEMENT_ACTION_LABELS,
  PHASE_ACTION_LABELS,
  PHASE_LABELS,
  PHASE_STATE_LABELS,
  REGISTER_TABS,
  STATUS_LABELS,
  type DeliverableKind,
  type EngagementAction,
  type Phase,
  type PhaseAction,
} from './admLabels'
import { PhaseIncomplete, type Candidate, type Engagement } from './useEngagements'

const props = defineProps<{
  board: Engagement
  /** The deliverables a report template writes (docs/adr/0089), as the server lists them. */
  producers?: Partial<Record<DeliverableKind, unknown>>
}>()
const emit = defineEmits<{
  move: [action: EngagementAction, done: (failure: unknown) => void]
  advance: [phase: Phase, action: PhaseAction, done: (failure: unknown) => void]
  link: [kind: DeliverableKind, elementId: string, done: (failure: unknown) => void]
  waive: [kind: DeliverableKind, reason: string, done: (failure: unknown) => void]
  unlink: [deliverableId: string, done: (failure: unknown) => void]
  document: [kind: DeliverableKind, elementId: string, done: (failure: unknown) => void]
  candidates: [kind: DeliverableKind, answer: (found: unknown) => void]
}>()

const { me, canWrite } = useMe()
const canApprove = computed(() => me.value?.can_approve === true)

/** Whose gesture this is: the API says which need an approver; the role decides the rest. */
function mine(offer: { needs_approver: boolean }): boolean {
  return offer.needs_approver ? canApprove.value : canWrite.value
}

const failure = ref('')
const missing = ref<DeliverableKind[]>([])
const busy = ref(false)

function settle(caught: unknown): void {
  busy.value = false
  if (caught === null || caught === undefined) {
    failure.value = ''
    missing.value = []
    return
  }
  failure.value = messageOf(caught)
  missing.value = caught instanceof PhaseIncomplete ? caught.missing : []
}

function begin(): void {
  busy.value = true
  failure.value = ''
  missing.value = []
}

function move(action: EngagementAction): void {
  begin()
  emit('move', action, settle)
}

function advance(phase: Phase, action: PhaseAction): void {
  begin()
  emit('advance', phase, action, settle)
}

// --- Linking and waiving, one kind at a time --------------------------------
const editing = ref<DeliverableKind | null>(null)
const options = ref<Candidate[]>([])
const chosen = ref('')
const reason = ref('')

function edit(kind: DeliverableKind): void {
  editing.value = kind
  options.value = []
  chosen.value = ''
  reason.value = ''
  emit('candidates', kind, (found) => {
    if (Array.isArray(found)) {
      options.value = found as Candidate[]
    } else {
      failure.value = messageOf(found)
    }
  })
}

function linkChosen(kind: DeliverableKind): void {
  begin()
  emit('link', kind, chosen.value, (caught) => {
    settle(caught)
    if (!caught) editing.value = null
  })
}

function waiveWithReason(kind: DeliverableKind): void {
  begin()
  emit('waive', kind, reason.value, (caught) => {
    settle(caught)
    if (!caught) editing.value = null
  })
}

function unlink(id: string): void {
  begin()
  emit('unlink', id, settle)
}

function generate(kind: DeliverableKind, elementId: string): void {
  begin()
  emit('document', kind, elementId, settle)
}

/**
 * A document is offered where a template writes this kind and the API still offers
 * a gesture on it — the same test as « Lier ou dispenser », never a restated status.
 */
const documented = (row: { kind: DeliverableKind; actions: readonly string[] }) =>
  canWrite.value && props.producers?.[row.kind] !== undefined && row.actions.length > 0

const deliverablesOf = (kind: DeliverableKind) =>
  props.board.deliverables.filter((deliverable) => deliverable.kind === kind)
</script>

<template>
  <section :aria-label="board.name" class="board">
    <header>
      <h3>{{ board.name }}</h3>
      <p>
        <span class="status">{{ STATUS_LABELS[board.status] }}</span>
        · périmètre <strong>{{ board.scope_path }}</strong>
        <span v-if="board.scope_frozen_by"> · publié en {{ board.scope_frozen_by.version }}</span>
      </p>
      <p v-if="board.description">{{ board.description }}</p>
      <div class="actions">
        <ReportDialog subject-kind="engagement" :subject-id="board.id" label="Rapport…" />
        <template v-for="offer in board.actions" :key="offer.action">
          <button v-if="mine(offer)" type="button" :disabled="busy" @click="move(offer.action)">
            {{ ENGAGEMENT_ACTION_LABELS[offer.action] }}
          </button>
        </template>
      </div>
    </header>

    <div v-if="failure" role="alert" class="failure">
      <p>{{ failure }}</p>
      <ul v-if="missing.length > 0">
        <li v-for="kind in missing" :key="kind">
          {{ DELIVERABLE_LABELS[kind] }}
        </li>
      </ul>
    </div>

    <h4>Phases</h4>
    <ol class="phases">
      <li v-for="row in board.phases" :key="row.phase" :class="['phase', row.state]">
        <div role="group" :aria-label="PHASE_LABELS[row.phase]">
          <strong>{{ PHASE_LABELS[row.phase] }}</strong>
          <span>{{ PHASE_STATE_LABELS[row.state] }}</span>
          <span v-if="row.iteration > 1"> · itération {{ row.iteration }}</span>
          <span v-if="row.out_of_order" class="hint"> · hors de l’ordre</span>
          <span v-if="row.missing.length > 0" class="hint">
            · attend
            {{ row.missing.map((kind) => DELIVERABLE_LABELS[kind]).join(', ') }}
          </span>
          <template v-for="offer in row.actions" :key="offer.action">
            <button
              v-if="mine(offer)"
              type="button"
              :disabled="busy"
              @click="advance(row.phase, offer.action)"
            >
              {{ PHASE_ACTION_LABELS[offer.action] }}
            </button>
          </template>
        </div>
      </li>
    </ol>

    <h4>Livrables</h4>
    <ul class="kinds">
      <li v-for="row in board.kinds" :key="row.kind" :aria-label="DELIVERABLE_LABELS[row.kind]">
        <strong>{{ DELIVERABLE_LABELS[row.kind] }}</strong>
        — {{ DELIVERABLE_STATE_LABELS[row.state] }}
        <RouterLink
          v-if="REGISTER_TABS[row.kind]"
          :to="{ path: '/conformite', query: { tab: REGISTER_TABS[row.kind] } }"
        >
          Voir le registre
        </RouterLink>
        <ul>
          <li v-for="deliverable in deliverablesOf(row.kind)" :key="deliverable.id">
            <span v-if="deliverable.element_name">{{ deliverable.element_name }}</span>
            <span v-else>dispensé : {{ deliverable.waived_reason }}</span>
            <button
              v-if="deliverable.element_id && documented(row)"
              type="button"
              :disabled="busy"
              @click="generate(row.kind, deliverable.element_id)"
            >
              Générer le document
            </button>
            <button
              v-if="canWrite && row.actions.length > 0"
              type="button"
              :disabled="busy"
              @click="unlink(deliverable.id)"
            >
              Retirer
            </button>
          </li>
        </ul>
        <button
          v-if="canWrite && row.actions.length > 0 && editing !== row.kind"
          type="button"
          :disabled="busy"
          @click="edit(row.kind)"
        >
          Lier ou dispenser
        </button>
        <form
          v-if="canWrite && row.actions.length > 0 && editing === row.kind"
          class="link"
          @submit.prevent
        >
          <label v-if="row.actions.includes('link')">
            Élément
            <select v-model="chosen">
              <option value="" disabled>—</option>
              <option v-for="option in options" :key="option.id" :value="option.id">
                {{ option.name }}
              </option>
            </select>
          </label>
          <button
            v-if="row.actions.includes('link')"
            type="button"
            :disabled="busy || !chosen"
            @click="linkChosen(row.kind)"
          >
            Lier
          </button>
          <label v-if="row.actions.includes('waive')">
            Motif de dispense
            <input v-model="reason" maxlength="2000" />
          </label>
          <button
            v-if="row.actions.includes('waive')"
            type="button"
            :disabled="busy || !reason.trim()"
            @click="waiveWithReason(row.kind)"
          >
            Dispenser
          </button>
          <button type="button" @click="editing = null">Fermer</button>
        </form>
      </li>
    </ul>

    <h4>Parties prenantes</h4>
    <ul>
      <li v-for="member in board.stakeholders" :key="member.element_id">
        {{ member.name }}
      </li>
      <li v-if="board.stakeholders.length === 0">Aucune.</li>
    </ul>
    <h4>Principes</h4>
    <ul>
      <li v-for="member in board.principles" :key="member.element_id">
        {{ member.name }}
      </li>
      <li v-if="board.principles.length === 0">Aucun.</li>
    </ul>
  </section>
</template>

<style scoped>
.board header p {
  margin: 0.25rem 0;
}
.actions,
.phase div {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
}
.phases {
  list-style: none;
  padding: 0;
}
.phase {
  border-left: 4px solid var(--border, #ccc);
  padding: 0.35rem 0.6rem;
  margin-bottom: 0.3rem;
}
.phase.in_progress {
  border-color: var(--accent, #2563eb);
}
.phase.completed {
  border-color: #16a34a;
}
.phase.skipped {
  opacity: 0.7;
}
.hint {
  color: var(--muted, #666);
}
.failure {
  color: var(--danger, #b91c1c);
}
.link {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
}
</style>
