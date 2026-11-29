// The capability map's state: the tree the server built, the maturities it read,
// the gaps and levels it computed (docs/adr/0085). Nothing is recomputed here.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import type { AnalysisScope } from '../../lib/analysisScope'
import { useLatestRequest } from '../../lib/latest'

export type CapabilityMapRead = components['schemas']['CapabilityMapRead']
export type CapabilityNodeRead = components['schemas']['CapabilityNodeRead']

export function useCapabilityMap() {
  const map = ref<CapabilityMapRead | null>(null)
  const request = useLatestRequest()

  async function load(scope: AnalysisScope): Promise<void> {
    await request.run(
      async (signal) =>
        unwrap(await api.GET('/analytics/capability-map', { params: { query: scope }, signal })),
      (answer) => {
        map.value = answer
      },
      () => {
        map.value = null
      },
    )
  }

  return { map, status: request.status, error: request.error, load }
}
