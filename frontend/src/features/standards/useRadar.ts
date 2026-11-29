// The radar's state: the server's answer, and nothing worked out here — the ring,
// the sector and the colour level of each blip are decided by the API
// (docs/adr/0085). Each change of scope aborts the previous question.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import type { AnalysisScope } from '../../lib/analysisScope'
import { useLatestRequest } from '../../lib/latest'

export type RadarRead = components['schemas']['RadarRead']
export type RadarBlipRead = components['schemas']['RadarBlipRead']
export type RadarSectorRead = components['schemas']['RadarSectorRead']

export function useRadar() {
  const radar = ref<RadarRead | null>(null)
  const request = useLatestRequest()

  async function load(scope: AnalysisScope): Promise<void> {
    await request.run(
      async (signal) =>
        unwrap(await api.GET('/analytics/technology-radar', { params: { query: scope }, signal })),
      (answer) => {
        radar.value = answer
      },
      () => {
        radar.value = null
      },
    )
  }

  return { radar, status: request.status, error: request.error, load }
}
