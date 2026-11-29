<script setup lang="ts">
// One viewpoint of Appendix C read in full: who it is for, what they worry
// about, and which element types a diagram declaring it may show.
//
// Everything comes from `/metamodel/viewpoints` (docs/adr/0081). The stakeholders
// and concerns are the standard's own words, in English; the names are translated.
import { VIEWPOINT_CATEGORY_LABELS, VIEWPOINT_LABELS, type ViewpointRead } from './useViewpoints'

defineProps<{
  viewpoint: ViewpointRead
  /** The display form of an element type, from `/metamodel`. */
  typeLabel: (value: string) => string
}>()
</script>

<template>
  <article class="viewpoint" :aria-label="`Point de vue ${VIEWPOINT_LABELS[viewpoint.id]}`">
    <h4>
      {{ VIEWPOINT_LABELS[viewpoint.id] }}
      <span class="hint">({{ viewpoint.name }}, {{ VIEWPOINT_CATEGORY_LABELS[viewpoint.category] }})</span>
    </h4>
    <dl>
      <dt>Parties prenantes</dt>
      <dd>{{ viewpoint.stakeholders.join(', ') }}</dd>
      <dt>Préoccupations</dt>
      <dd>{{ viewpoint.concerns.join(', ') }}</dd>
      <dt>Types d'éléments admis ({{ viewpoint.element_types.length }})</dt>
      <dd>
        <ul class="types">
          <li v-for="type in viewpoint.element_types" :key="type">{{ typeLabel(type) }}</li>
        </ul>
      </dd>
    </dl>
  </article>
</template>

<style scoped>
.viewpoint h4 {
  margin: 0 0 0.4rem;
}
dl {
  display: grid;
  gap: 0.3rem;
  margin: 0;
}
dt {
  font-size: 0.85rem;
  font-weight: 600;
}
dd {
  margin: 0;
}
.types {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  margin: 0;
  padding: 0;
  list-style: none;
}
.types li {
  font-size: 0.85rem;
  padding: 0.1rem 0.5rem;
  border: 1px solid var(--border);
  border-radius: 999px;
}
.hint {
  font-weight: 400;
  opacity: 0.75;
}
</style>
