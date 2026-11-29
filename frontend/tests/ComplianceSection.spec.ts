import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, ref } from 'vue'
import { createMemoryHistory } from 'vue-router'

import type { components } from '../src/api/schema'
import ComplianceSection from '../src/features/compliance/ComplianceSection.vue'
import { RULE_LABELS } from '../src/features/quality/labels'
import { useMe } from '../src/lib/me'
import { createAppRouter } from '../src/router'
import { stubApi, type Route } from './support/api'

type ReviewRead = components['schemas']['ReviewRead']
type DispensationRead = components['schemas']['DispensationRead']
type ChangeRequestRead = components['schemas']['ChangeRequestRead']

const REVIEW = '11111111-1111-1111-1111-111111111111'
const DISPENSATION = '22222222-2222-2222-2222-222222222222'
const REQUEST = '33333333-3333-3333-3333-333333333333'
const AT = '2026-11-29T12:00:00Z'

function aReview(overrides: Partial<ReviewRead> = {}): ReviewRead {
  return {
    id: REVIEW,
    title: 'Revue du CRM',
    summary: '',
    state: 'submitted',
    engagement_id: null,
    subject_element_id: 'crm',
    subject_name: 'CRM',
    revision: 2,
    created_by_sub: 'editor',
    submitted_by_sub: 'editor',
    decided_by_sub: null,
    decided_at: null,
    decision_note: '',
    created_at: AT,
    updated_at: AT,
    assessments: [
      {
        criterion_element_id: 'p1',
        criterion_name: 'Données maîtres uniques',
        criterion_type: 'principle',
        level: 'non_conformant',
        comment: '',
      },
    ],
    outcome: 'non_conformant',
    counts: [{ level: 'non_conformant', count: 1 }],
    covered: 0,
    uncovered: 1,
    actions: [
      { action: 'approve', needs_approver: true },
      { action: 'reject', needs_approver: true },
    ],
    ...overrides,
  }
}

function aDispensation(overrides: Partial<DispensationRead> = {}): DispensationRead {
  return {
    id: DISPENSATION,
    subject_element_id: 'crm',
    subject_name: 'CRM',
    criterion_element_id: 'p1',
    criterion_name: 'Données maîtres uniques',
    engagement_id: null,
    review_id: null,
    justification: '<b>Fournisseur</b> en retard',
    conditions: '',
    expires_on: '2026-11-01',
    state: 'granted',
    expired: true,
    in_force: false,
    revision: 2,
    requested_by_sub: 'editor',
    decided_by_sub: 'approver',
    decided_at: AT,
    decision_note: '',
    created_at: AT,
    decisions: ['revoke'],
    ...overrides,
  }
}

function aRequest(overrides: Partial<ChangeRequestRead> = {}): ChangeRequestRead {
  return {
    id: REQUEST,
    title: 'Remplacer le CRM',
    description: '',
    state: 'submitted',
    engagement_id: null,
    classification: null,
    consequence: null,
    assessment: '',
    revision: 1,
    requested_by_sub: 'editor',
    decided_by_sub: null,
    decided_at: null,
    decision_note: '',
    resulting_engagement_id: null,
    created_at: AT,
    updated_at: AT,
    elements: [{ element_id: 'crm', name: 'CRM' }],
    actions: [{ action: 'assess', needs_approver: false }],
    ...overrides,
  }
}

function page<T>(items: T[]) {
  return { items, total: items.length, limit: 200, offset: 0 }
}

const REVIEWS: Route = {
  path: '/compliance/reviews',
  body: page([
    {
      id: REVIEW,
      title: 'Revue du CRM',
      state: 'submitted',
      engagement_id: null,
      subject_element_id: 'crm',
      subject_name: 'CRM',
      updated_at: AT,
      criteria: 1,
    },
  ]),
}
const ONE_REVIEW: Route = { path: `/compliance/reviews/${REVIEW}`, body: aReview() }
const REGISTER: Route = { path: '/dispensations', body: page([aDispensation()]) }
const REQUESTS: Route = { path: '/change-requests', body: page([aRequest()]) }
const CONTRACTS: Route = { path: '/compliance/contracts', body: page([]) }
const LIMITS = {
  review_title: 200,
  review_summary: 4000,
  assessment_comment: 2000,
  decision_note: 1234,
  justification: 4000,
  conditions: 2000,
  change_title: 77,
  change_description: 888,
  change_assessment: 999,
}
const CATALOGUE: Route = {
  path: '/compliance/levels',
  body: {
    levels: [],
    criterion_types: [],
    standard_types: [],
    standard_property: 'standard_status',
    change_classes: [],
    max_dispensation_days: 731,
    text_limits: LIMITS,
  },
}
const ROUTES = [REVIEWS, ONE_REVIEW, REGISTER, REQUESTS, CONTRACTS, CATALOGUE]

async function open(query = '', routes: Route[] = ROUTES) {
  const calls = stubApi(routes)
  const router = createAppRouter(createMemoryHistory())
  await router.push(`/conformite${query}`)
  await router.isReady()
  const view = render(ComplianceSection, { global: { plugins: [router] } })
  return { calls, router, ...view }
}

function as(canWrite: boolean, canApprove: boolean): void {
  vi.mocked(useMe).mockReturnValue({
    me: ref({ username: 'someone', can_write: canWrite, can_approve: canApprove }),
    canWrite: computed(() => canWrite),
    error: ref(null),
    load: vi.fn(() => Promise.resolve()),
  })
}

describe('ComplianceSection', () => {
  afterEach(() => {
    as(true, false)
    vi.unstubAllGlobals()
  })

  it('keeps the tab in the URL', async () => {
    const { router } = await open()

    expect(await screen.findByRole('link', { name: 'Revue du CRM' })).toBeTruthy()
    await fireEvent.click(screen.getByRole('tab', { name: 'Dérogations' }))

    await waitFor(() => {
      expect(router.currentRoute.value.query.tab).toBe('derogations')
    })
    expect(screen.getByRole('tab', { name: 'Dérogations' }).getAttribute('aria-selected')).toBe(
      'true',
    )
  })

  it('reads the filter from the URL and asks the API for the expired ones', async () => {
    const { calls } = await open('?tab=derogations&etat=expired')

    await screen.findByRole('listitem', { name: /CRM/ })
    const asked = calls.find((call) => call.url.pathname === '/dispensations')
    expect(asked?.url.searchParams.get('expired')).toBe('true')
  })

  it('marks an expired dispensation', async () => {
    await open('?tab=derogations')

    const row = await screen.findByRole('listitem', { name: /CRM/ })
    expect(within(row).getByText(/Expirée/)).toBeTruthy()
  })

  it('renders a justification as text', async () => {
    await open(`?tab=derogations&dispensation=${DISPENSATION}`)

    const row = await screen.findByRole('listitem', { name: /CRM/ })
    expect(within(row).getByText(/<b>Fournisseur<\/b> en retard/)).toBeTruthy()
    expect(row.querySelector('b')).toBeNull()
  })

  it('offers the decision only to an approver', async () => {
    await open(`?tab=derogations&dispensation=${DISPENSATION}`)
    await screen.findByRole('listitem', { name: /CRM/ })
    expect(screen.queryByRole('button', { name: 'Révoquer' })).toBeNull()

    as(false, true)
    await open(`?tab=revues&review=${REVIEW}`)
    const sheet = await screen.findByRole('region', { name: 'Revue du CRM' })
    expect(within(sheet).getByRole('button', { name: 'Approuver' })).toBeTruthy()
  })

  it('hides a review decision from an editor', async () => {
    await open(`?tab=revues&review=${REVIEW}`)

    const sheet = await screen.findByRole('region', { name: 'Revue du CRM' })
    expect(within(sheet).queryByRole('button')).toBeNull()
    expect(within(sheet).getByText('Non conforme', { selector: 'strong' })).toBeTruthy()
  })

  it('sends the revision it read with a decision', async () => {
    as(false, true)
    const { calls } = await open(`?tab=derogations&dispensation=${DISPENSATION}`, [
      ...ROUTES,
      {
        method: 'POST',
        path: `/dispensations/${DISPENSATION}/decision`,
        body: aDispensation({ state: 'revoked', decisions: [], revision: 3 }),
      },
    ])

    await fireEvent.click(await screen.findByRole('button', { name: 'Révoquer' }))

    const sent = await waitFor(() => {
      const found = calls.find((call) => call.method === 'POST')
      expect(found).toBeDefined()
      return found
    })
    expect(sent?.body).toEqual({ decision: 'revoke', expected_revision: 2, note: '' })
  })

  it('assesses a change request with the class chosen', async () => {
    const { calls } = await open(`?tab=demandes&request=${REQUEST}`, [
      ...ROUTES,
      {
        method: 'POST',
        path: `/change-requests/${REQUEST}/assessment`,
        body: aRequest({
          state: 'assessed',
          classification: 'rearchitecting',
          consequence: 'new_cycle',
          revision: 2,
          actions: [],
        }),
      },
    ])

    const item = await screen.findByRole('listitem', { name: 'Remplacer le CRM' })
    await fireEvent.update(within(item).getByLabelText('Classe'), 'rearchitecting')
    await fireEvent.click(within(item).getByRole('button', { name: 'Évaluer' }))

    expect(await screen.findByText(/Nouveau cycle ADM/)).toBeTruthy()
    const sent = calls.find((call) => call.method === 'POST')
    expect(sent?.body).toEqual({
      classification: 'rearchitecting',
      assessment: '',
      expected_revision: 1,
    })
  })

  it('hides every write control from a reader', async () => {
    as(false, false)
    await open(`?tab=demandes&request=${REQUEST}`)

    await screen.findByRole('listitem', { name: 'Remplacer le CRM' })
    expect(screen.queryByRole('form', { name: 'Nouvelle demande de changement' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Évaluer' })).toBeNull()
  })

  it('says when the page shows fewer than the API holds', async () => {
    const truncated: Route = {
      path: '/dispensations',
      body: { ...page([aDispensation()]), total: 350 },
    }
    await open('?tab=derogations', [truncated, ...ROUTES])

    expect(await screen.findByText(/1 sur 350/)).toBeTruthy()
  })

  it('says nothing when the page holds everything', async () => {
    await open('?tab=derogations')

    await screen.findByRole('listitem', { name: /CRM/ })
    expect(screen.queryByText(/ sur \d+/)).toBeNull()
  })

  it('reads the bounds of its texts from the API', async () => {
    await open('?tab=demandes')

    const title = await screen.findByRole('textbox', { name: 'Titre' })
    await waitFor(() => {
      expect(title.getAttribute('maxlength')).toBe('77')
    })
    expect(screen.getByRole('textbox', { name: 'Description' }).getAttribute('maxlength')).toBe(
      '888',
    )
  })

  it('names the engagement a review judged, even once it is deleted', async () => {
    const orphan: Route = {
      path: `/compliance/reviews/${REVIEW}`,
      body: aReview({
        subject_element_id: null,
        subject_name: null,
        engagement_id: null,
        engagement_name: 'Refonte',
      }),
    }
    await open(`?tab=revues&review=${REVIEW}`, [orphan, ...ROUTES])

    expect(await screen.findByText(/engagement : Refonte/)).toBeTruthy()
  })

  it('labels the dispensation_expired rule', () => {
    expect(RULE_LABELS.dispensation_expired).toBe('Dérogation expirée')
  })
})
