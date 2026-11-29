<script setup lang="ts">
// The dispensation register (docs/adr/0086). `expired` and `in_force` are the
// API's, computed for today; a decision (grant, refuse, revoke) is offered to
// an approver only, and the API checks it again. Texts are rendered as text.
import { computed, ref } from 'vue'

import { messageOf } from '../../lib/api'
import { useMe } from '../../lib/me'
import {
  DECISION_LABELS,
  DISPENSATION_STATE_LABELS,
  type DispensationDecision,
} from './complianceLabels'
import type { Dispensation } from './useDispensations'
import type { TextLimits } from './useGovernanceCatalogue'

defineProps<{
  dispensations: Dispensation[]
  selected: string
  limits?: TextLimits | undefined
}>()
const emit = defineEmits<{
  select: [id: string]
  decide: [
    dispensation: Dispensation,
    decision: DispensationDecision,
    note: string,
    done: (failure: unknown) => void,
  ]
}>()

const { me } = useMe()
const canApprove = computed(() => me.value?.can_approve === true)

const note = ref('')
const busy = ref(false)
const failure = ref('')

function decide(dispensation: Dispensation, decision: DispensationDecision): void {
  busy.value = true
  failure.value = ''
  emit('decide', dispensation, decision, note.value, (caught) => {
    busy.value = false
    if (caught) {
      failure.value = messageOf(caught)
    } else {
      note.value = ''
    }
  })
}
</script>

<template>
  <p v-if="dispensations.length === 0">Aucune dérogation.</p>
  <ul v-else class="register">
    <li
      v-for="item in dispensations"
      :key="item.id"
      :aria-label="`${item.subject_name} — ${item.criterion_name}`"
      :class="{ selected: item.id === selected }"
    >
      <button type="button" class="link" @click="emit('select', item.id)">
        {{ item.subject_name }} — {{ item.criterion_name }}
      </button>
      <span> · {{ DISPENSATION_STATE_LABELS[item.state] }}</span>
      <span> · jusqu’au {{ item.expires_on }}</span>
      <strong v-if="item.expired" class="expired"> · Expirée</strong>
      <div v-if="item.id === selected" class="detail">
        <p class="text">Justification : {{ item.justification }}</p>
        <p v-if="item.conditions" class="text">Conditions : {{ item.conditions }}</p>
        <p v-if="item.decision_note" class="text">Motif : {{ item.decision_note }}</p>
        <div
          v-if="canApprove && item.decisions.length > 0"
          role="group"
          aria-label="Décision sur la dérogation"
          class="actions"
        >
          <label>
            Motif
            <textarea v-model="note" :maxlength="limits?.decision_note" rows="2" />
          </label>
          <button
            v-for="decision in item.decisions"
            :key="decision"
            type="button"
            :disabled="busy"
            @click="decide(item, decision)"
          >
            {{ DECISION_LABELS[decision] }}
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
.expired {
  color: var(--danger, #b00020);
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
