// Architecture contracts (docs/adr/0086): `contract` elements, read with the
// engagements that hold them as a deliverable. Nothing is written here: a
// contract is signed by its element's review.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'

export type Contract = components['schemas']['ContractRead']

export function useContracts() {
  /** How many the API holds: past one page, more than the list shows. */
  const total = ref(0)
  const contracts = ref<Contract[]>([])
  const listing = useLatestRequest()

  async function load(): Promise<void> {
    await listing.run(
      async (signal) =>
        unwrap(
          await api.GET('/compliance/contracts', {
            params: { query: { limit: 200 } },
            signal,
          }),
        ),
      (answer) => {
        contracts.value = answer.items
        total.value = answer.total
      },
    )
  }

  return { contracts, total, status: listing.status, error: listing.error, load }
}
