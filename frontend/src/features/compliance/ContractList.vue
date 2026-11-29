<script setup lang="ts">
// Architecture contracts (docs/adr/0086): read only. A contract is a
// `contract` element, signed by its review and dated by its validity.
import { RouterLink } from 'vue-router'

import { APPROVAL_LABELS } from './complianceLabels'
import type { Contract } from './useContracts'

defineProps<{ contracts: Contract[] }>()
</script>

<template>
  <p v-if="contracts.length === 0">Aucun contrat d’architecture.</p>
  <table v-else>
    <thead>
      <tr>
        <th scope="col">Contrat</th>
        <th scope="col">Signature</th>
        <th scope="col">Validité</th>
        <th scope="col">Engagements</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="item in contracts" :key="item.element_id">
        <td>
          <RouterLink :to="{ path: '/elements', query: { element: item.element_id } }">
            {{ item.name }}
          </RouterLink>
        </td>
        <td>
          {{ APPROVAL_LABELS[item.approval_state] }}<span v-if="item.locked"> · verrouillé</span>
        </td>
        <td>{{ item.valid_from ?? '…' }} → {{ item.valid_until ?? '…' }}</td>
        <td>
          <template v-for="(engagement, index) in item.engagements" :key="engagement.engagement_id">
            <span v-if="index > 0">, </span>
            <RouterLink
              :to="{
                path: '/engagements',
                query: { engagement: engagement.engagement_id },
              }"
            >
              {{ engagement.name }}
            </RouterLink>
          </template>
        </td>
      </tr>
    </tbody>
  </table>
</template>
