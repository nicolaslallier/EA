<script setup lang="ts">
// One compliance review (docs/adr/0086): its lines, its outcome computed by
// the API for today, and one button per gesture the API offers — an editor's,
// or an approver's when `needs_approver`. Texts are rendered as text.
import { computed, ref } from 'vue'

import { messageOf } from '../../lib/api'
import { useMe } from '../../lib/me'
import {
  LEVEL_LABELS,
  OUTCOME_LABELS,
  REVIEW_ACTION_LABELS,
  REVIEW_STATE_LABELS,
  type ReviewAction,
} from './complianceLabels'
import type { Review } from './useReviews'
import type { TextLimits } from './useGovernanceCatalogue'

const props = defineProps<{ review: Review; limits?: TextLimits | undefined }>()
const emit = defineEmits<{
  move: [action: ReviewAction, note: string, done: (failure: unknown) => void]
}>()

const { me, canWrite } = useMe()
const canApprove = computed(() => me.value?.can_approve === true)
const offered = computed(() =>
  props.review.actions.filter((offer) =>
    offer.needs_approver ? canApprove.value : canWrite.value,
  ),
)
const decides = computed(() => offered.value.some((offer) => offer.needs_approver))

const note = ref('')
const busy = ref(false)
const failure = ref('')

function move(action: ReviewAction): void {
  busy.value = true
  failure.value = ''
  emit('move', action, note.value, (caught) => {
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
  <section class="sheet" :aria-label="review.title">
    <h3>{{ review.title }}</h3>
    <p>
      {{ REVIEW_STATE_LABELS[review.state] }} · révision {{ review.revision }}
      <span v-if="review.subject_name"> · sujet : {{ review.subject_name }}</span>
      <span v-if="review.engagement_name"> · engagement : {{ review.engagement_name }}</span>
    </p>
    <p v-if="review.summary" class="text">{{ review.summary }}</p>
    <p>
      Résultat : <strong>{{ OUTCOME_LABELS[review.outcome] }}</strong>
      <span v-if="review.covered > 0">
        · {{ review.covered }} écart(s) couvert(s) par dérogation</span
      >
      <span v-if="review.uncovered > 0"> · {{ review.uncovered }} écart(s) sans dérogation</span>
    </p>
    <table v-if="review.assessments.length > 0">
      <thead>
        <tr>
          <th scope="col">Critère</th>
          <th scope="col">Niveau</th>
          <th scope="col">Commentaire</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="line in review.assessments" :key="line.criterion_name">
          <td>
            {{ line.criterion_name }}
            <span v-if="line.criterion_element_id === null" class="muted">(supprimé)</span>
          </td>
          <td>{{ LEVEL_LABELS[line.level] }}</td>
          <td class="text">{{ line.comment }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else>Aucun critère évalué.</p>
    <p v-if="review.decision_note" class="text">Motif : {{ review.decision_note }}</p>

    <div v-if="offered.length > 0" class="actions" role="group" aria-label="Gestes sur la revue">
      <label v-if="decides">
        Motif de la décision
        <textarea v-model="note" :maxlength="limits?.decision_note" rows="2" />
      </label>
      <button
        v-for="offer in offered"
        :key="offer.action"
        type="button"
        :disabled="busy"
        @click="move(offer.action)"
      >
        {{ REVIEW_ACTION_LABELS[offer.action] }}
      </button>
    </div>
    <p v-if="failure" role="alert">{{ failure }}</p>
  </section>
</template>

<style scoped>
.text {
  white-space: pre-wrap;
}
.muted {
  color: var(--muted, #666);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
}
</style>
