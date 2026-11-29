import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, ref } from 'vue'
import { createMemoryHistory } from 'vue-router'

import type { components } from '../src/api/schema'
import EngagementsSection from '../src/features/engagements/EngagementsSection.vue'
import { useMe } from '../src/lib/me'
import { createAppRouter } from '../src/router'
import { stubApi, type Route } from './support/api'

type EngagementRead = components['schemas']['EngagementRead']
type PhaseRead = components['schemas']['PhaseRead']
type DeliverableRead = components['schemas']['DeliverableRead']

afterEach(() => {
  vi.unstubAllGlobals()
})

const ID = '11111111-1111-1111-1111-111111111111'

function aPhase(overrides: Partial<PhaseRead> = {}): PhaseRead {
  return {
    phase: 'b',
    state: 'not_started',
    iteration: 0,
    runs: [],
    actions: [],
    missing: [],
    out_of_order: false,
    ...overrides,
  }
}

function aBoard(overrides: Partial<EngagementRead> = {}): EngagementRead {
  return {
    id: ID,
    name: 'Refonte facturation',
    description: '',
    status: 'active',
    scope_package_id: '22222222-2222-2222-2222-222222222222',
    scope_path: 'Facturation',
    scope_frozen_by: null,
    work_package_id: null,
    revision: 3,
    created_at: '2026-11-29T12:00:00Z',
    updated_at: '2026-11-29T12:00:00Z',
    created_by_sub: 'editor',
    closed_at: null,
    phases: [
      aPhase({
        phase: 'a',
        state: 'in_progress',
        iteration: 1,
        actions: [{ action: 'complete', needs_approver: false }],
        missing: ['architecture_vision'],
      }),
      aPhase({
        phase: 'b',
        actions: [
          { action: 'start', needs_approver: false },
          { action: 'skip', needs_approver: false },
        ],
      }),
      aPhase({
        phase: 'g',
        state: 'in_progress',
        iteration: 1,
        actions: [{ action: 'complete', needs_approver: true }],
      }),
      aPhase({
        phase: 'requirements_management',
        state: 'in_progress',
        iteration: 1,
      }),
    ],
    deliverables: [],
    kinds: [
      { kind: 'architecture_vision', state: 'expected', actions: ['link', 'waive'] },
      { kind: 'compliance_assessment', state: 'expected', actions: [] },
    ],
    stakeholders: [{ element_id: 'p1', name: 'DSI' }],
    principles: [],
    actions: [
      { action: 'close', needs_approver: true },
      { action: 'cancel', needs_approver: true },
    ],
    ...overrides,
  }
}

const LIST: Route = {
  path: '/engagements',
  body: {
    items: [
      {
        id: ID,
        name: 'Refonte facturation',
        status: 'active',
        scope_package_id: '22222222-2222-2222-2222-222222222222',
        updated_at: '2026-11-29T12:00:00Z',
        in_progress: ['a'],
      },
    ],
    total: 1,
    limit: 50,
    offset: 0,
  },
}
const BOARD: Route = { path: `/engagements/${ID}`, body: aBoard() }
const PACKAGES: Route = { path: '/packages', body: [] }
const TEMPLATES: Route = {
  path: '/report-templates',
  body: [
    {
      id: 'inventaire-paquet',
      version: 1,
      title: 'Inventaire d’un paquet',
      subjects: ['package'],
      formats: ['html'],
      family: 'general',
      deliverable_kind: null,
    },
    {
      id: 'togaf-architecture-vision',
      version: 2,
      title: 'Vision d’architecture (TOGAF)',
      subjects: ['engagement', 'package'],
      formats: ['html', 'pdf'],
      family: 'togaf',
      deliverable_kind: 'architecture_vision',
    },
  ],
}

function linked(id: string, kind: DeliverableRead['kind'], name: string): DeliverableRead {
  return {
    id,
    kind,
    state: 'draft',
    element_id: `e-${id}`,
    element_name: name,
    element_type: 'deliverable',
    waived_reason: null,
    created_at: '2026-11-29T12:00:00Z',
  }
}

/** A vision a template writes, and a deliverable of a kind no template writes. */
const LINKED = aBoard({
  deliverables: [
    linked('d1', 'architecture_vision', 'Vision 2027'),
    linked('d2', 'compliance_assessment', 'Revue du socle'),
  ],
})

async function open(query = '', routes: Route[] = [LIST, BOARD, PACKAGES, TEMPLATES]) {
  const calls = stubApi(routes)
  const router = createAppRouter(createMemoryHistory())
  await router.push(`/engagements${query}`)
  await router.isReady()
  const view = render(EngagementsSection, { global: { plugins: [router] } })
  return { calls, router, ...view }
}

function as(canWrite: boolean, canApprove: boolean): void {
  vi.mocked(useMe).mockReturnValue({
    me: ref({
      username: 'someone',
      can_write: canWrite,
      can_approve: canApprove,
    }),
    canWrite: computed(() => canWrite),
    error: ref(null),
    load: vi.fn(() => Promise.resolve()),
  })
}

describe('EngagementsSection', () => {
  afterEach(() => {
    as(true, false)
  })

  it('lists the engagements with the phases in progress', async () => {
    await open()

    expect(await screen.findByRole('link', { name: 'Refonte facturation' })).toBeTruthy()
    expect(screen.getByText(/Phase A/)).toBeTruthy()
  })

  it('opens the board named by ?engagement=', async () => {
    await open(`?engagement=${ID}`)

    const board = await screen.findByRole('region', {
      name: 'Refonte facturation',
    })
    expect(within(board).getByText('Facturation')).toBeTruthy()
    expect(within(board).getByText('DSI')).toBeTruthy()
  })

  it('draws one button per transition the API offers, and no other', async () => {
    await open(`?engagement=${ID}`)

    const b = await screen.findByRole('group', { name: /Phase B/ })
    expect(
      within(b)
        .getAllByRole('button')
        .map((button) => button.textContent?.trim()),
    ).toEqual(['Démarrer', 'Passer'])
    const a = screen.getByRole('group', { name: /Phase A/ })
    expect(
      within(a)
        .getAllByRole('button')
        .map((b) => b.textContent?.trim()),
    ).toEqual(['Terminer'])
  })

  it('sends the revision it read with a phase transition', async () => {
    const { calls } = await open(`?engagement=${ID}`, [
      LIST,
      BOARD,
      PACKAGES,
      {
        method: 'POST',
        path: `/engagements/${ID}/phases/b/transitions`,
        body: aBoard({ revision: 4 }),
      },
    ])

    const b = await screen.findByRole('group', { name: /Phase B/ })
    await fireEvent.click(within(b).getByRole('button', { name: 'Démarrer' }))

    const sent = await waitFor(() => {
      const found = calls.find((call) => call.method === 'POST')
      expect(found).toBeDefined()
      return found
    })
    expect(sent?.body).toEqual({
      action: 'start',
      expected_revision: 3,
      note: '',
    })
  })

  it('shows what is missing when a completion is refused', async () => {
    await open(`?engagement=${ID}`, [
      LIST,
      BOARD,
      PACKAGES,
      {
        method: 'POST',
        path: `/engagements/${ID}/phases/a/transitions`,
        status: 422,
        body: {
          error: 'phase_incomplete',
          detail: 'phase a waits for 1 deliverable(s)',
          missing: ['architecture_vision'],
        },
      },
    ])

    const a = await screen.findByRole('group', { name: /Phase A/ })
    await fireEvent.click(within(a).getByRole('button', { name: 'Terminer' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Vision d’architecture')
  })

  it('hides what needs an approver from an editor', async () => {
    await open(`?engagement=${ID}`)

    const g = await screen.findByRole('group', { name: /Phase G/ })
    expect(within(g).queryByRole('button')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Clore' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Annuler l’engagement' })).toBeNull()
  })

  it('offers an approver what needs one', async () => {
    as(false, true)
    await open(`?engagement=${ID}`)

    const g = await screen.findByRole('group', { name: /Phase G/ })
    expect(within(g).getByRole('button', { name: 'Terminer' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Clore' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Annuler l’engagement' })).toBeTruthy()
  })

  it('offers to link or waive only the deliverables the API offers it on', async () => {
    await open(`?engagement=${ID}`)

    const vision = await screen.findByRole('listitem', { name: 'Vision d’architecture' })
    expect(within(vision).getByRole('button', { name: 'Lier ou dispenser' })).toBeTruthy()
    const compliance = screen.getByRole('listitem', { name: 'Évaluation de conformité' })
    expect(within(compliance).queryByRole('button')).toBeNull()
  })

  it('points the register-fed deliverables at the compliance register', async () => {
    await open(`?engagement=${ID}`)

    const compliance = await screen.findByRole('listitem', { name: 'Évaluation de conformité' })
    const link = within(compliance).getByRole('link', { name: 'Voir le registre' })
    expect(link.getAttribute('href')).toBe('/conformite?tab=revues')
    const vision = screen.getByRole('listitem', { name: 'Vision d’architecture' })
    expect(within(vision).queryByRole('link')).toBeNull()
  })

  it('offers nothing on the deliverables of a closed engagement', async () => {
    const closed = aBoard({
      status: 'closed',
      actions: [{ action: 'reopen', needs_approver: true }],
      kinds: [{ kind: 'architecture_vision', state: 'waived', actions: [] }],
      deliverables: [
        {
          id: 'd1',
          kind: 'architecture_vision',
          state: 'waived',
          element_id: null,
          element_name: null,
          element_type: null,
          waived_reason: 'programme',
          created_at: '2026-11-29T12:00:00Z',
        },
      ],
    })
    await open(`?engagement=${ID}`, [LIST, { path: `/engagements/${ID}`, body: closed }, PACKAGES])

    const vision = await screen.findByRole('listitem', { name: 'Vision d’architecture' })
    expect(within(vision).queryByRole('button')).toBeNull()
  })

  it('hides every write control from a reader', async () => {
    as(false, false)
    await open(`?engagement=${ID}`)

    await screen.findByRole('region', { name: 'Refonte facturation' })
    // A reader may still download a report: that is a read.
    expect(screen.queryAllByRole('button').map((button) => button.textContent?.trim())).toEqual([
      'Rapport…',
    ])
    expect(screen.queryByRole('form', { name: 'Nouvel engagement' })).toBeNull()
  })

  it('offers a report on the engagement, with the templates that take one', async () => {
    await open(`?engagement=${ID}`)

    const board = await screen.findByRole('region', { name: 'Refonte facturation' })
    await fireEvent.click(within(board).getByRole('button', { name: 'Rapport…' }))

    const template = await within(board).findByLabelText('Modèle')
    const offered = within(template)
      .getAllByRole('option')
      .map((option) => option.textContent?.trim())
    expect(offered).toEqual(['Vision d’architecture (TOGAF)'])
  })

  it('generates the document of a linked deliverable, then reads the board again', async () => {
    const { calls } = await open(`?engagement=${ID}`, [
      LIST,
      { path: `/engagements/${ID}`, body: LINKED },
      PACKAGES,
      TEMPLATES,
      { method: 'POST', path: '/reports', status: 201, body: { key: 'reports/v.pdf' } },
    ])

    const vision = await screen.findByRole('listitem', { name: 'Vision d’architecture' })
    await fireEvent.click(await within(vision).findByRole('button', { name: 'Générer le document' }))

    const sent = await waitFor(() => {
      const found = calls.find((call) => call.method === 'POST')
      expect(found).toBeDefined()
      return found
    })
    expect(sent?.body).toEqual({
      template: 'togaf-architecture-vision',
      subject: { kind: 'engagement', id: ID },
      format: 'pdf',
      deliverable: { element_id: 'e-d1', expected_revision: 3 },
    })
    await waitFor(() => {
      expect(calls.filter((call) => call.url.pathname === `/engagements/${ID}`)).toHaveLength(2)
    })
  })

  it('offers no document where no template writes the deliverable', async () => {
    await open(`?engagement=${ID}`, [LIST, { path: `/engagements/${ID}`, body: LINKED }, PACKAGES, TEMPLATES])

    const vision = await screen.findByRole('listitem', { name: 'Vision d’architecture' })
    await within(vision).findByRole('button', { name: 'Générer le document' })
    const compliance = screen.getByRole('listitem', { name: 'Évaluation de conformité' })
    expect(within(compliance).queryByRole('button', { name: 'Générer le document' })).toBeNull()
  })

  it('shows a refused document in the board, naming the stored file', async () => {
    await open(`?engagement=${ID}`, [
      LIST,
      { path: `/engagements/${ID}`, body: LINKED },
      PACKAGES,
      TEMPLATES,
      {
        method: 'POST',
        path: '/reports',
        status: 409,
        body: {
          error: 'deliverable_link_failed',
          detail: "the report was stored as 'reports/v.pdf' but could not be attached",
        },
      },
    ])

    const vision = await screen.findByRole('listitem', { name: 'Vision d’architecture' })
    await fireEvent.click(await within(vision).findByRole('button', { name: 'Générer le document' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('reports/v.pdf')
  })

  it('offers no document to a reader', async () => {
    as(false, false)
    await open(`?engagement=${ID}`, [LIST, { path: `/engagements/${ID}`, body: LINKED }, PACKAGES, TEMPLATES])

    await screen.findByRole('region', { name: 'Refonte facturation' })
    expect(screen.queryByRole('button', { name: 'Générer le document' })).toBeNull()
  })

  it('offers no document where the API offers nothing on the deliverable', async () => {
    // An active engagement, but no link offered on the vision: the API's word wins.
    const kinds: EngagementRead['kinds'] = [
      { kind: 'architecture_vision', state: 'expected', actions: [] },
    ]
    await open(`?engagement=${ID}`, [
      LIST,
      { path: `/engagements/${ID}`, body: { ...LINKED, kinds } },
      PACKAGES,
      TEMPLATES,
    ])

    await screen.findByRole('region', { name: 'Refonte facturation' })
    expect(screen.queryByRole('button', { name: 'Générer le document' })).toBeNull()
  })
})
