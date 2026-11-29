// The vocabulary of governance as the API serves it (docs/adr/0086): read once
// per screen, so the bounds of every text are the domain's and never a copy
// written here. Until it answers, no bound is drawn — the API still refuses.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'

export type TextLimits = components['schemas']['GovernanceTextLimitsRead']

export function useGovernanceCatalogue() {
  const limits = ref<TextLimits | null>(null)
  const reading = useLatestRequest()

  async function load(): Promise<void> {
    await reading.run(
      async (signal) => unwrap(await api.GET('/compliance/levels', { signal })),
      (answer) => {
        limits.value = answer.text_limits
      },
    )
  }

  return { limits, status: reading.status, error: reading.error, load }
}
