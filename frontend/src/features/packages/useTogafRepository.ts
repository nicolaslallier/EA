// The TOGAF Architecture Repository, laid out by one idempotent call (docs/adr/0082).
//
// A write triggered by a click, not a question the screen asks again: a
// `pending` flag is enough, `useLatestRequest` is for loads. What the call
// created and what it found is the server's answer, kept as it comes.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, messageOf, unwrap } from '../../lib/api'

export type TogafRepositoryRead = components['schemas']['TogafRepositoryRead']

export function useTogafRepository() {
  const result = ref<TogafRepositoryRead | null>(null)
  const error = ref('')
  const pending = ref(false)

  /**
   * Resolves either way: a refusal lands in `error`, for the screen to show.
   * A blank `rootName` is not sent, so the server's default name applies — the SPA keeps no copy.
   */
  async function create(rootName: string): Promise<TogafRepositoryRead | null> {
    pending.value = true
    error.value = ''
    result.value = null
    try {
      result.value = unwrap(
        await api.POST('/togaf/repository', {
          body: rootName.trim() ? { root_name: rootName } : {},
        }),
      )
    } catch (caught) {
      error.value = messageOf(caught)
    } finally {
      pending.value = false
    }
    return result.value
  }

  return { result, error, pending, create }
}
