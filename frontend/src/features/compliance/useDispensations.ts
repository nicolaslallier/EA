// The dispensation register (docs/adr/0086): soonest expiry first, filtered
// by state or by `expired` — which the API computes for today, never this
// browser's clock. Deciding is an approver's; the API checks it again.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'
import type { DispensationDecision, DispensationState } from './complianceLabels'

export type Dispensation = components['schemas']['DispensationRead']

/** A filter of the register: a state, or « expired » (granted and past its day). */
export type RegisterFilter = DispensationState | 'expired' | ''

export function useDispensations() {
  /** How many the API holds: past one page, more than the list shows. */
  const total = ref(0)
  const dispensations = ref<Dispensation[]>([])
  const listing = useLatestRequest()

  async function load(filter: RegisterFilter = ''): Promise<void> {
    const query = filter === 'expired' ? { expired: true } : filter === '' ? {} : { state: filter }
    await listing.run(
      async (signal) =>
        unwrap(
          await api.GET('/dispensations', {
            params: { query: { limit: 200, ...query } },
            signal,
          }),
        ),
      (answer) => {
        dispensations.value = answer.items
        total.value = answer.total
      },
    )
  }

  function landed(answer: Dispensation): Dispensation {
    dispensations.value = dispensations.value.map((item) => (item.id === answer.id ? answer : item))
    return answer
  }

  async function decide(
    current: Dispensation,
    decision: DispensationDecision,
    note = '',
  ): Promise<Dispensation> {
    return landed(
      unwrap(
        await api.POST('/dispensations/{dispensation_id}/decision', {
          params: { path: { dispensation_id: current.id } },
          body: { decision, expected_revision: current.revision, note },
        }),
      ),
    )
  }

  return {
    dispensations,
    total,
    status: listing.status,
    error: listing.error,
    load,
    decide,
  }
}
