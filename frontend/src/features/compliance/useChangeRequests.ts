// Phase H change requests (docs/adr/0087). Submitting, assessing and closing
// are an editor's; approving and rejecting an approver's. Approving creates
// no engagement: the consequence of the class is advice, shown.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'
import type { ChangeClass, ChangeRequestState } from './complianceLabels'

export type ChangeRequest = components['schemas']['ChangeRequestRead']

export function useChangeRequests() {
  /** How many the API holds: past one page, more than the list shows. */
  const total = ref(0)
  const requests = ref<ChangeRequest[]>([])
  const listing = useLatestRequest()

  async function load(state?: ChangeRequestState): Promise<void> {
    await listing.run(
      async (signal) =>
        unwrap(
          await api.GET('/change-requests', {
            params: { query: { limit: 200, ...(state ? { state } : {}) } },
            signal,
          }),
        ),
      (answer) => {
        requests.value = answer.items
        total.value = answer.total
      },
    )
  }

  function landed(answer: ChangeRequest): ChangeRequest {
    const known = requests.value.some((item) => item.id === answer.id)
    requests.value = known
      ? requests.value.map((item) => (item.id === answer.id ? answer : item))
      : [answer, ...requests.value]
    return answer
  }

  async function submit(title: string, description: string): Promise<ChangeRequest> {
    return landed(unwrap(await api.POST('/change-requests', { body: { title, description } })))
  }

  async function assess(
    current: ChangeRequest,
    classification: ChangeClass,
    assessment: string,
  ): Promise<ChangeRequest> {
    return landed(
      unwrap(
        await api.POST('/change-requests/{request_id}/assessment', {
          params: { path: { request_id: current.id } },
          body: {
            classification,
            assessment,
            expected_revision: current.revision,
          },
        }),
      ),
    )
  }

  async function decide(
    current: ChangeRequest,
    action: 'approve' | 'reject',
    note = '',
  ): Promise<ChangeRequest> {
    return landed(
      unwrap(
        await api.POST('/change-requests/{request_id}/decision', {
          params: { path: { request_id: current.id } },
          body: { action, note, expected_revision: current.revision },
        }),
      ),
    )
  }

  async function close(current: ChangeRequest): Promise<ChangeRequest> {
    return landed(
      unwrap(
        await api.POST('/change-requests/{request_id}/close', {
          params: { path: { request_id: current.id } },
          body: { expected_revision: current.revision },
        }),
      ),
    )
  }

  return {
    requests,
    total,
    status: listing.status,
    error: listing.error,
    load,
    submit,
    assess,
    decide,
    close,
  }
}
