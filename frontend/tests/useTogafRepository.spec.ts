import { afterEach, describe, expect, it, vi } from 'vitest'

import { useTogafRepository } from '../src/features/packages/useTogafRepository'
import { stubApi } from './support/api'

afterEach(() => {
  vi.unstubAllGlobals()
})

const ANSWER = {
  root_id: 'r',
  packages: [
    { id: 'r', path: 'EA', created: true },
    { id: 'm', path: 'EA / Architecture Metamodel', created: false },
  ],
  profile: { id: 'p', created: true, stereotypes_added: ['Principe TOGAF'] },
}

describe('useTogafRepository', () => {
  it('posts the root name and keeps the answer', async () => {
    const calls = stubApi([{ method: 'POST', path: '/togaf/repository', body: ANSWER }])
    const togaf = useTogafRepository()

    await togaf.create('EA')

    expect(calls[0]?.body).toEqual({ root_name: 'EA' })
    expect(togaf.result.value).toEqual(ANSWER)
    expect(togaf.error.value).toBe('')
  })

  it('keeps a refusal in error, and forgets the previous answer', async () => {
    stubApi([{ method: 'POST', path: '/togaf/repository', body: ANSWER }])
    const togaf = useTogafRepository()
    await togaf.create('EA')

    stubApi([
      {
        method: 'POST',
        path: '/togaf/repository',
        status: 409,
        body: { error: 'package_frozen', detail: 'Le paquet « EA » est publié en v1.0.0.' },
      },
    ])
    await togaf.create('EA')

    expect(togaf.result.value).toBeNull()
    expect(togaf.error.value).toBe('Le paquet « EA » est publié en v1.0.0.')
  })

  it('is pending while the request is in flight', async () => {
    stubApi([{ method: 'POST', path: '/togaf/repository', body: ANSWER }])
    const togaf = useTogafRepository()

    const running = togaf.create('EA')
    expect(togaf.pending.value).toBe(true)
    await running

    expect(togaf.pending.value).toBe(false)
  })
})
