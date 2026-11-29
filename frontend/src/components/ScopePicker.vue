<script setup lang="ts">
// Which part of the model an analysis reads: all of it, a package (sub-packages
// included) or a saved query. The lists are asked for once; the choice is the
// URL's (`lib/analysisScope.ts`), the screen writes it there.
import { onMounted } from 'vue'

import { usePackages } from '../features/packages/usePackages'
import { useSavedQueries } from '../features/search/useSavedQueries'

defineProps<{ id: string; value: string }>()
const emit = defineEmits<{ change: [value: string] }>()

const packages = usePackages()
const savedQueries = useSavedQueries()

onMounted(async () => {
  await Promise.all([packages.load(), savedQueries.load()])
})
</script>

<template>
  <div class="field">
    <label :for="id">Périmètre</label>
    <select :id="id" :value="value" @change="emit('change', ($event.target as HTMLSelectElement).value)">
      <option value="">Tout le modèle</option>
      <optgroup v-if="packages.packages.value.length > 0" label="Un paquet">
        <option v-for="entry in packages.packages.value" :key="entry.id" :value="`pkg:${entry.id}`">
          {{ entry.path }}
        </option>
      </optgroup>
      <optgroup v-if="savedQueries.queries.value.length > 0" label="Une requête enregistrée">
        <option v-for="entry in savedQueries.queries.value" :key="entry.id" :value="`q:${entry.id}`">
          {{ entry.name }}
        </option>
      </optgroup>
    </select>
  </div>
</template>
