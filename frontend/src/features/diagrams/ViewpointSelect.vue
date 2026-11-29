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
</script>

<template>
  <select
    :id="id"
    :value="modelValue"
    :disabled="disabled"
    @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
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
