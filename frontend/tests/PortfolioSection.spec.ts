import { fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'

import PortfolioSection from '../src/features/portfolio/PortfolioSection.vue'
import { createAppRouter } from '../src/router'
import { aPortfolio, aPortfolioApplication, stubApi } from './support/api'

afterEach(() => {
  vi.unstubAllGlobals()
})

async function open(portfolio = aPortfolio(), query = '') {
  const calls = stubApi([
    { path: '/analytics/application-portfolio', body: portfolio },
    { path: '/packages', body: [] },
    { path: '/queries', body: [] },
  ])
  const router = createAppRouter(createMemoryHistory())
  await router.push(`/analyse/portefeuille${query}`)
  await router.isReady()
  const view = render(PortfolioSection, { global: { plugins: [router] } })
  return { calls, router, ...view }
}

describe('PortfolioSection', () => {
  it('marks a diverging decision', async () => {
    await open(aPortfolio([aPortfolioApplication({ decision: 'invest', diverges: true })]))

    const table = await screen.findByRole('table')
    expect(within(table).getByText(/diverge du quadrant/)).toBeInTheDocument()
    expect(within(table).getByText('Migrer')).toBeInTheDocument()
    expect(screen.getByText(/1 décision TIME diffère/)).toBeInTheDocument()
  })

  it('does not ask the API again when a square is opened', async () => {
    const { calls, router } = await open()
    const square = await screen.findByRole('button', { name: /Métier 4, technique 2 .* 1 application/ })
    const before = calls.filter((c) => c.url.pathname === '/analytics/application-portfolio').length

    await fireEvent.click(square)
    await waitFor(() => expect(router.currentRoute.value.query.case).toBe('4-2'))
    await router.replace({ query: { ...router.currentRoute.value.query, asof: '2026-01-01' } })
    await waitFor(() => expect(router.currentRoute.value.query.asof).toBe('2026-01-01'))

    expect(calls.filter((c) => c.url.pathname === '/analytics/application-portfolio').length).toBe(before)
    expect(before).toBe(1)
  })

  it('lists the applications of a clicked cell', async () => {
    const { router } = await open()

    const square = await screen.findByRole('button', { name: /Métier 4, technique 2 .* 1 application/ })
    await fireEvent.click(square)

    await waitFor(() => expect(router.currentRoute.value.query.case).toBe('4-2'))
    const list = await screen.findByRole('list', { name: /applications de la case/i })
    expect(within(list).getByText('CRM')).toBeInTheDocument()
  })

  it('opens the cell the URL names', async () => {
    await open(aPortfolio(), '?case=4-2')

    expect(await screen.findByRole('list', { name: /applications de la case/i })).toBeInTheDocument()
  })

  it('counts each quadrant and the unscored', async () => {
    await open(aPortfolio([aPortfolioApplication(), aPortfolioApplication({ element_id: 'z', name: 'Z', quadrant: null, business_fit: null })]))

    const tiles = within(await screen.findByRole('list', { name: 'Quadrants' }))
    expect(tiles.getByText('2 applications')).toBeInTheDocument()
    expect(tiles.getByText('Non notées').nextElementSibling).toHaveTextContent('1')
  })

  it('draws the threshold the server sent', async () => {
    const { container } = await open()
    await screen.findByRole('img', { name: /grille TIME/i })

    expect(container.querySelectorAll('line.quadrant__threshold')).toHaveLength(2)
  })
})
