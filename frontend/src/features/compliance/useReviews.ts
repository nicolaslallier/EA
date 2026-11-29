// Compliance reviews (docs/adr/0086): the list, one review, its gestures.
//
// The list and the open review are two independent questions (one
// `useLatestRequest` each). Every gesture sends the `revision` of the review
// it was drawn from and replaces it with the answer; a refusal raises, for
// the screen to show.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'
import type { ReviewAction, ReviewState } from './complianceLabels'

export type Review = components['schemas']['ReviewRead']
export type ReviewSummary = components['schemas']['ReviewSummaryRead']

export function useReviews() {
  /** How many the API holds: past one page, more than the list shows. */
  const total = ref(0)
  const reviews = ref<ReviewSummary[]>([])
  const review = ref<Review | null>(null)
  const listing = useLatestRequest()
  const opening = useLatestRequest()

  async function load(state?: ReviewState): Promise<void> {
    await listing.run(
      async (signal) =>
        unwrap(
          await api.GET('/compliance/reviews', {
            params: { query: { limit: 200, ...(state ? { state } : {}) } },
            signal,
          }),
        ),
      (answer) => {
        reviews.value = answer.items
        total.value = answer.total
      },
    )
  }

  async function open(id: string): Promise<void> {
    review.value = null
    await opening.run(
      async (signal) =>
        unwrap(
          await api.GET('/compliance/reviews/{review_id}', {
            params: { path: { review_id: id } },
            signal,
          }),
        ),
      (answer) => {
        review.value = answer
      },
    )
  }

  function close(): void {
    opening.cancel()
    review.value = null
  }

  async function move(current: Review, action: ReviewAction, note = ''): Promise<Review> {
    const answer = unwrap(
      await api.POST('/compliance/reviews/{review_id}/transitions', {
        params: { path: { review_id: current.id } },
        body: { action, expected_revision: current.revision, note },
      }),
    )
    review.value = answer
    return answer
  }

  return {
    reviews,
    total,
    status: listing.status,
    error: listing.error,
    review,
    reviewStatus: opening.status,
    reviewError: opening.error,
    load,
    open,
    close,
    move,
  }
}
