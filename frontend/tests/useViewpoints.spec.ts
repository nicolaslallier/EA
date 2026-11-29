import { afterEach, describe, expect, it, vi } from 'vitest'

import { useViewpoints } from '../src/features/metamodel/useViewpoints'
import { stubApi, VIEWPOINTS } from './support/api'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useViewpoints', () => {
  it('loads the library once, from the backend', async () => {
    const calls = stubApi([{ path: '/metamodel/viewpoints', body: VIEWPOINTS }])

    const library = useViewpoints()
    await Promise.all([library.load(), library.load()])
    await library.load()

    expect(calls.map((call) => call.url.pathname)).toEqual(['/metamodel/viewpoints'])
    expect(library.viewpoints.value).toHaveLength(2)
    expect(library.find('organization')?.name).toBe('Organization')
    expect(library.find('')).toBeUndefined()
    expect(library.byCategory.value.map((group) => group.category)).toEqual([
      'composition',
      'cooperation',
    ])
  })

  it('keeps a load failure in error, and asks again next time', async () => {
    const calls = stubApi([
      { path: '/metamodel/viewpoints', status: 500, body: { error: 'internal_error', detail: 'Boom' } },
    ])

    const library = useViewpoints()
    await library.load()
    await library.load()

    expect(library.error.value).not.toBe('')
    expect(library.viewpoints.value).toEqual([])
    expect(calls).toHaveLength(2)
  })
})
