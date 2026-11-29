import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'

import CapabilityMapSection from '../src/features/capabilities/CapabilityMapSection.vue'
import { valueOf } from '../src/features/capabilities/presentation'
import { createAppRouter } from '../src/router'
import { aCapabilityMap, aCapabilityNode, stubApi } from './support/api'

afterEach(() => {
  vi.unstubAllGlobals()
})

async function open(map = aCapabilityMap(), query = '') {
  const calls = stubApi([
    { path: '/analytics/capability-map', body: map },
    { path: '/packages', body: [] },
    { path: '/queries', body: [] },
  ])
  const router = createAppRouter(createMemoryHistory())
  await router.push(`/analyse/capacites${query}`)
  await router.isReady()
  const view = render(CapabilityMapSection, { global: { plugins: [router] } })
  return { calls, router, ...view }
}

describe('the value of a box', () => {
  it('prints the maturity, the target or a signed gap', () => {
    const node = aCapabilityNode()
    expect(valueOf(node, 'actuelle', 5)).toBe('actuelle 2/5')
    expect(valueOf(node, 'cible', 5)).toBe('cible 4/5')
    expect(valueOf(node, 'ecart', 5)).toBe('écart +2')
    expect(valueOf(aCapabilityNode({ gap: -1 }), 'ecart', 5)).toBe('écart -1')
    expect(valueOf(aCapabilityNode({ current: null }), 'actuelle', 5)).toBe('actuelle —')
  })

  it('reads the top of the scale from the answer', () => {
    expect(valueOf(aCapabilityNode(), 'actuelle', 4)).toBe('actuelle 2/4')
  })
})

describe('CapabilityMapSection', () => {
  it('prints the value in the cell', async () => {
    await open()

    const map = await screen.findByRole('img', { name: /carte de capacités/i })
    expect(within(map).getByText('Facturer')).toBeInTheDocument()
    expect(within(map).getByText('actuelle 2/5')).toBeInTheDocument()
  })

  it('switches between current, target and gap', async () => {
    const { router } = await open()
    const map = await screen.findByRole('img', { name: /carte de capacités/i })

    await fireEvent.click(screen.getByLabelText('Écart à la cible'))

    await waitFor(() => expect(router.currentRoute.value.query.vue).toBe('ecart'))
    expect(await within(map).findByText('écart +2')).toBeInTheDocument()
  })

  it('reads the mode from the URL', async () => {
    await open(aCapabilityMap(), '?vue=cible')

    expect(await screen.findByText('cible 4/5', { selector: 'text' })).toBeInTheDocument()
  })

  it('does not ask the API again when the mode changes', async () => {
    const { calls, router } = await open()
    await screen.findByRole('img', { name: /carte de capacités/i })

    await fireEvent.click(screen.getByLabelText('Écart à la cible'))
    await waitFor(() => expect(router.currentRoute.value.query.vue).toBe('ecart'))
    await router.replace({ query: { ...router.currentRoute.value.query, asof: '2026-01-01' } })
    await waitFor(() => expect(router.currentRoute.value.query.asof).toBe('2026-01-01'))

    expect(calls.filter((c) => c.url.pathname === '/analytics/capability-map')).toHaveLength(1)
  })

  it('takes the number of regressions from the server', async () => {
    await open(aCapabilityMap({ regressions: 0, nodes: [aCapabilityNode({ gap: -2 })] }))
    await screen.findByRole('img', { name: /carte de capacités/i })

    expect(screen.queryByText(/cible inférieure/i)).not.toBeInTheDocument()
  })

  it('names a target below the current maturity', async () => {
    await open(
      aCapabilityMap({ nodes: [aCapabilityNode({ current: 4, target: 2, gap: -2 })], regressions: 1 }),
    )

    expect(await screen.findByText(/cible inférieure/i)).toBeInTheDocument()
  })

  it('nests a child inside its parent', async () => {
    const parent = aCapabilityNode({ element_id: 'p', name: 'Vendre' })
    const child = aCapabilityNode({ element_id: 'c', name: 'Livrer', parent_id: 'p', depth: 1 })
    await open(aCapabilityMap({ nodes: [parent, child], total: 2 }))

    const map = await screen.findByRole('img', { name: /carte de capacités/i })
    expect(within(map).getByText('Vendre')).toBeInTheDocument()
    expect(within(map).getByText('Livrer')).toBeInTheDocument()
  })
})
