<script setup lang="ts">
// A choice of ArchiMate viewpoint, grouped as Appendix C groups them.
//
// It decides nothing: the list is `/metamodel/viewpoints`, the names are a
// translation table, and '' means "no viewpoint — any element" (docs/adr/0081).
import { computed } from 'vue'

import {
  VIEWPOINT_CATEGORY_LABELS,
  VIEWPOINT_LABELS,
  groupByCategory,
  type ViewpointRead,
} from '../metamodel/useViewpoints'

const props = defineProps<{
  id: string
  viewpoints: ViewpointRead[]
  modelValue: string
  disabled?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const groups = computed(() => groupByCategory(props.viewpoints))

/**
 * Hand the choice up, then show the value the parent holds again: if it takes the choice
 * its next render sets it, and if not (a refused PATCH) the select does not lie.
 */
function choose(event: Event): void {
  const select = event.target as HTMLSelectElement
  emit('update:modelValue', select.value)
  select.value = props.modelValue
}
</script>

<template>
  <select
    :id="id"
    :value="modelValue"
    :disabled="disabled"
    @change="choose"
  >
    <option value="">Aucun (tous les éléments)</option>
    <optgroup
      v-for="group in groups"
      :key="group.category"
      :label="VIEWPOINT_CATEGORY_LABELS[group.category]"
    >
      <option v-for="viewpoint in group.viewpoints" :key="viewpoint.id" :value="viewpoint.id">
        {{ VIEWPOINT_LABELS[viewpoint.id] }}
      </option>
    </optgroup>
  </select>
</template>
