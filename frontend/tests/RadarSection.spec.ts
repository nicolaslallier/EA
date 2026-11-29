import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'

import RadarSection from '../src/features/standards/RadarSection.vue'
import { scopeOf, scopeParams, scopeValue } from '../src/lib/analysisScope'
import { createAppRouter } from '../src/router'
import { aPackage, aRadar, stubApi, type Route } from './support/api'

afterEach(() => {
  vi.unstubAllGlobals()
})

const LISTS: Route[] = [
  { path: '/packages', body: [aPackage()] },
  { path: '/queries', body: [] },
  { path: '/metamodel', body: { element_types: [], relationship_types: [] } },
]

async function open(radar = aRadar(), query = '') {
  const calls = stubApi([{ path: '/analytics/technology-radar', body: radar }, ...LISTS])
  const router = createAppRouter(createMemoryHistory())
  await router.push(`/analyse/radar-technologique${query}`)
  await router.isReady()
  const view = render(RadarSection, { global: { plugins: [router] } })
  return { calls, router, ...view }
}

describe('the analysis scope in the URL', () => {
  it('reads a package or a query, the package first', () => {
    expect(scopeOf({ package: 'p' })).toEqual({ package_id: 'p' })
    expect(scopeOf({ query: 'q' })).toEqual({ query_id: 'q' })
    expect(scopeOf({ package: 'p', query: 'q' })).toEqual({ package_id: 'p' })
    expect(scopeOf({})).toEqual({})
    expect(scopeValue({ query: 'q' })).toBe('q:q')
  })

  it('clears the other key when one is chosen', () => {
    expect(scopeParams('pkg:p')).toEqual({ package: 'p', query: undefined })
    expect(scopeParams('q:q')).toEqual({ package: undefined, query: 'q' })
    expect(scopeParams('')).toEqual({ package: undefined, query: undefined })
  })
})

describe('RadarSection', () => {
  it('shows the unclassified count', async () => {
    await open()

    expect(await screen.findByText(/1 sans statut/)).toBeInTheDocument()
  })

  it('links a blip to its element', async () => {
    await open()

    const radar = await screen.findByRole('img', { name: /radar technologique/i })
    const link = radar.querySelector('a')
    expect(link).toHaveAttribute('href', '/elements?element=bbbbbbbb-0000-4000-8000-000000000001')
  })

  it('names the status in French in the table', async () => {
    await open()

    const table = await screen.findByRole('table')
    expect(within(table).getByRole('cell', { name: 'Standard' })).toBeInTheDocument()
    expect(within(table).getByText('PostgreSQL')).toBeInTheDocument()
  })

  it('names what does not read', async () => {
    await open(
      aRadar({
        blips: [],
        unreadable: [{ element_id: 'x', name: 'Redis', keys: ['standard_status'] }],
      }),
    )

    expect(await screen.findByText('Redis')).toBeInTheDocument()
    expect(screen.getByText(/aucun standard à placer/i)).toBeInTheDocument()
  })

  it('does not ask the API again when another key of the URL changes', async () => {
    const { calls, router } = await open()
    await screen.findByRole('img', { name: /radar technologique/i })

    await router.replace({ query: { ...router.currentRoute.value.query, asof: '2026-01-01' } })
    await waitFor(() => expect(router.currentRoute.value.query.asof).toBe('2026-01-01'))

    expect(calls.filter((c) => c.url.pathname === '/analytics/technology-radar')).toHaveLength(1)
  })

  it('names a category spelled like a type apart from that type', async () => {
    await open(
      aRadar({
        sectors: [
          { key: 'type:artifact', kind: 'element_type', name: 'artifact' },
          { key: 'category:artifact', kind: 'category', name: 'Artifact' },
        ],
        blips: [
          { ...aRadar().blips[0], element_id: 'a', name: 'jar', element_type: 'artifact', sector: 'type:artifact' },
          { ...aRadar().blips[0], element_id: 'b', name: 'Kafka', sector: 'category:artifact' },
        ],
      }),
    )

    const legend = await screen.findByRole('list', { name: 'Secteurs' })
    expect(within(legend).getAllByRole('listitem')).toHaveLength(2)
    expect(within(legend).getByText('Artifact')).toBeInTheDocument()
  })

  it('keeps the package in the URL', async () => {
    const { calls, router } = await open()
    await screen.findByRole('img', { name: /radar technologique/i })
    const picker = await screen.findByLabelText('Périmètre')
    await waitFor(() => expect(within(picker).getByText('Finance')).toBeInTheDocument())

    await fireEvent.update(picker, `pkg:${aPackage().id}`)

    await waitFor(() => expect(router.currentRoute.value.query.package).toBe(aPackage().id))
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.url.pathname === '/analytics/technology-radar' &&
            c.url.searchParams.get('package_id') === aPackage().id,
        ),
      ).toBe(true),
    )
  })
})
