// The TIME portfolio's state: the applications, the grid and the quadrant of
// each square, all the server's (docs/adr/0085) — the threshold included.
import { ref } from 'vue'

import type { components } from '../../api/schema'
import { api, unwrap } from '../../lib/api'
import type { AnalysisScope } from '../../lib/analysisScope'
import { useLatestRequest } from '../../lib/latest'

export type PortfolioRead = components['schemas']['PortfolioRead']
export type PortfolioApplicationRead = components['schemas']['PortfolioApplicationRead']
export type PortfolioCellRead = components['schemas']['PortfolioCellRead']
export type Quadrant = components['schemas']['Quadrant']

export function usePortfolio() {
  const portfolio = ref<PortfolioRead | null>(null)
  const request = useLatestRequest()

  async function load(scope: AnalysisScope): Promise<void> {
    await request.run(
      async (signal) =>
        unwrap(
          await api.GET('/analytics/application-portfolio', { params: { query: scope }, signal }),
        ),
      (answer) => {
        portfolio.value = answer
      },
      () => {
        portfolio.value = null
      },
    )
  }

  return { portfolio, status: request.status, error: request.error, load }
}
