<script setup lang="ts">
// Phase H change requests (docs/adr/0087): one button per gesture the API
// offers, an editor's or an approver's. Assessing asks for the class, whose
// consequence the API states; texts are rendered as text.
import { computed, ref } from 'vue'

import { messageOf } from '../../lib/api'
import { useMe } from '../../lib/me'
import {
  CHANGE_ACTION_LABELS,
  CHANGE_CLASS_LABELS,
  CHANGE_STATE_LABELS,
  CONSEQUENCE_LABELS,
  type ChangeClass,
  type ChangeRequestAction,
} from './complianceLabels'
import type { ChangeRequest } from './useChangeRequests'
import type { TextLimits } from './useGovernanceCatalogue'

export type ChangeGesture =
  | { action: 'assess'; classification: ChangeClass; assessment: string }
  | { action: 'approve' | 'reject'; note: string }
  | { action: 'close' }

defineProps<{
  requests: ChangeRequest[]
  selected: string
  limits?: TextLimits | undefined
}>()
const emit = defineEmits<{
  select: [id: string]
  act: [request: ChangeRequest, gesture: ChangeGesture, done: (failure: unknown) => void]
}>()

const { me, canWrite } = useMe()
const canApprove = computed(() => me.value?.can_approve === true)

function offered(request: ChangeRequest) {
  return request.actions.filter((offer) =>
    offer.needs_approver ? canApprove.value : canWrite.value,
  )
}

const classification = ref<ChangeClass>('incremental')
const assessment = ref('')
const note = ref('')
const busy = ref(false)
const failure = ref('')

function act(request: ChangeRequest, action: ChangeRequestAction): void {
  const gesture: ChangeGesture =
    action === 'assess'
      ? {
          action,
          classification: classification.value,
          assessment: assessment.value,
        }
      : action === 'close'
        ? { action }
        : { action, note: note.value }
  busy.value = true
  failure.value = ''
  emit('act', request, gesture, (caught) => {
    busy.value = false
    failure.value = caught ? messageOf(caught) : ''
  })
}
</script>

<template>
  <p v-if="requests.length === 0">Aucune demande de changement.</p>
  <ul v-else>
    <li v-for="item in requests" :key="item.id" :aria-label="item.title">
      <button type="button" class="link" @click="emit('select', item.id)">
        {{ item.title }}
      </button>
      <span> · {{ CHANGE_STATE_LABELS[item.state] }}</span>
      <span v-if="item.classification"> · {{ CHANGE_CLASS_LABELS[item.classification] }} </span>
      <div v-if="item.id === selected" class="detail">
        <p v-if="item.description" class="text">{{ item.description }}</p>
        <p v-if="item.consequence">Conséquence : {{ CONSEQUENCE_LABELS[item.consequence] }}</p>
        <p v-if="item.assessment" class="text">Analyse : {{ item.assessment }}</p>
        <p v-if="item.elements.length > 0">
          Touche : {{ item.elements.map((element) => element.name).join(', ') }}
        </p>
        <p v-if="item.decision_note" class="text">Motif : {{ item.decision_note }}</p>
        <div
          v-if="offered(item).length > 0"
          role="group"
          aria-label="Gestes sur la demande"
          class="actions"
        >
          <template v-if="offered(item).some((offer) => offer.action === 'assess')">
            <label>
              Classe
              <select v-model="classification">
                <option v-for="(label, value) in CHANGE_CLASS_LABELS" :key="value" :value="value">
                  {{ label }}
                </option>
              </select>
            </label>
            <label>
              Analyse
              <textarea v-model="assessment" :maxlength="limits?.change_assessment" rows="2" />
            </label>
          </template>
          <label v-if="offered(item).some((offer) => offer.needs_approver)">
            Motif
            <textarea v-model="note" :maxlength="limits?.decision_note" rows="2" />
          </label>
          <button
            v-for="offer in offered(item)"
            :key="offer.action"
            type="button"
            :disabled="busy"
            @click="act(item, offer.action)"
          >
            {{ CHANGE_ACTION_LABELS[offer.action] }}
          </button>
        </div>
        <p v-if="failure" role="alert">{{ failure }}</p>
      </div>
    </li>
  </ul>
</template>

<style scoped>
.text {
  white-space: pre-wrap;
}
.link {
  background: none;
  border: none;
  padding: 0;
  color: var(--link, inherit);
  text-decoration: underline;
  cursor: pointer;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
}
</style>
