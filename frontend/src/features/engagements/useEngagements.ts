// ADM engagements (docs/adr/0083): the list, one board, and the gestures on it.
//
// The list and the board are two independent questions (`useLatestRequest`,
// one instance each). Every write sends the `revision` of the board it was
// drawn from — never a later one — and replaces the board with the answer.
// A refusal raises: it is the screen's to show. A completion refused for
// missing deliverables (a phase, or closing) raises `PhaseIncomplete`, which
// carries their kinds.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, ApiError, unwrap } from '../../lib/api'
import { useLatestRequest } from '../../lib/latest'
import type { DeliverableKind, EngagementAction, Phase, PhaseAction } from './admLabels'

export type Engagement = components['schemas']['EngagementRead']
export type EngagementSummary = components['schemas']['EngagementSummaryRead']
export type Candidate = components['schemas']['ElementRead']

/** A completion the API refused because deliverables are missing. */
export class PhaseIncomplete extends ApiError {
  readonly missing: DeliverableKind[]

  constructor(error: ApiError, missing: DeliverableKind[]) {
    super(error.message, error.code, error.status)
    this.name = 'PhaseIncomplete'
    this.missing = missing
  }
}

function withMissing<T>(result: { data?: T; error?: unknown; response: Response }): T {
  try {
    return unwrap(result)
  } catch (caught) {
    const missing = (result.error as { missing?: unknown } | undefined)?.missing
    if (caught instanceof ApiError && Array.isArray(missing)) {
      throw new PhaseIncomplete(caught, missing as DeliverableKind[])
    }
    throw caught
  }
}

export function useEngagements() {
  const engagements = ref<EngagementSummary[]>([])
  const board = ref<Engagement | null>(null)
  const listing = useLatestRequest()
  const opening = useLatestRequest()

  async function load(): Promise<void> {
    await listing.run(
      async (signal) =>
        unwrap(
          await api.GET('/engagements', {
            params: { query: { limit: 200 } },
            signal,
          }),
        ),
      (answer) => {
        engagements.value = answer.items
      },
    )
  }

  async function open(id: string): Promise<void> {
    board.value = null
    await opening.run(
      async (signal) =>
        unwrap(
          await api.GET('/engagements/{engagement_id}', {
            params: { path: { engagement_id: id } },
            signal,
          }),
        ),
      (answer) => {
        board.value = answer
      },
    )
  }

  function close(): void {
    opening.cancel()
    board.value = null
  }

  function landed(answer: Engagement): Engagement {
    board.value = answer
    void load()
    return answer
  }

  async function create(name: string, scopePackageId: string): Promise<Engagement> {
    return landed(
      unwrap(
        await api.POST('/engagements', {
          body: { name, scope_package_id: scopePackageId },
        }),
      ),
    )
  }

  async function move(current: Engagement, action: EngagementAction): Promise<Engagement> {
    // Closing completes Requirements Management: it may be refused with `missing` too.
    return landed(
      withMissing(
        await api.POST('/engagements/{engagement_id}/transitions', {
          params: { path: { engagement_id: current.id } },
          body: { action, expected_revision: current.revision },
        }),
      ),
    )
  }

  async function advance(
    current: Engagement,
    phase: Phase,
    action: PhaseAction,
    note = '',
  ): Promise<Engagement> {
    return landed(
      withMissing(
        await api.POST('/engagements/{engagement_id}/phases/{phase}/transitions', {
          params: { path: { engagement_id: current.id, phase } },
          body: { action, expected_revision: current.revision, note },
        }),
      ),
    )
  }

  async function link(
    current: Engagement,
    kind: DeliverableKind,
    elementId: string,
  ): Promise<Engagement> {
    return landed(
      unwrap(
        await api.POST('/engagements/{engagement_id}/deliverables', {
          params: { path: { engagement_id: current.id } },
          body: {
            kind,
            element_id: elementId,
            expected_revision: current.revision,
          },
        }),
      ),
    )
  }

  async function waive(
    current: Engagement,
    kind: DeliverableKind,
    reason: string,
  ): Promise<Engagement> {
    return landed(
      unwrap(
        await api.POST('/engagements/{engagement_id}/deliverables', {
          params: { path: { engagement_id: current.id } },
          body: {
            kind,
            waived_reason: reason,
            expected_revision: current.revision,
          },
        }),
      ),
    )
  }

  async function unlink(current: Engagement, deliverableId: string): Promise<Engagement> {
    return landed(
      unwrap(
        await api.DELETE('/engagements/{engagement_id}/deliverables/{deliverable_id}', {
          params: {
            path: {
              engagement_id: current.id,
              deliverable_id: deliverableId,
            },
            query: { expected_revision: current.revision },
          },
        }),
      ),
    )
  }

  /**
   * Generate the document of a deliverable and file it (docs/adr/0089): the API
   * stores the report first, then links the element if it is not linked yet. The
   * board is read again, since a link moved its revision.
   */
  async function document(
    current: Engagement,
    template: string,
    format: 'html' | 'pdf' | 'docx',
    elementId: string,
  ): Promise<void> {
    unwrap(
      await api.POST('/reports', {
        body: {
          template,
          subject: { kind: 'engagement', id: current.id },
          format,
          deliverable: { element_id: elementId, expected_revision: current.revision },
        },
      }),
    )
    await open(current.id)
  }

  /**
   * The elements that may evidence a deliverable of this kind, asked for when a
   * link form opens. Which types those are is the catalogue's word, not ours.
   */
  async function candidates(kind: DeliverableKind): Promise<Candidate[]> {
    const catalogue = unwrap(await api.GET('/adm/catalogue'))
    const types = catalogue.deliverables.find((entry) => entry.kind === kind)?.evidence_types ?? []
    if (types.length === 0) {
      return []
    }
    const page = unwrap(
      await api.GET('/elements', {
        params: { query: { element_type: types, limit: 200 } },
      }),
    )
    return page.items
  }

  return {
    engagements,
    status: listing.status,
    error: listing.error,
    board,
    boardStatus: opening.status,
    boardError: opening.error,
    load,
    open,
    close,
    create,
    move,
    advance,
    link,
    waive,
    unlink,
    document,
    candidates,
  }
}
