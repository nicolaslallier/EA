import { describe, expect, it } from 'vitest'

import { CELL, MARGIN, layoutQuadrant, scaleOf } from '../src/lib/quadrantLayout'

const SCALE = [1, 2, 3, 4, 5]

function cells() {
  return SCALE.flatMap((business) =>
    SCALE.map((technical) => ({ business_fit: business, technical_fit: technical, count: 0 })),
  )
}

describe('layoutQuadrant', () => {
  it('maps a score pair to one cell', () => {
    const layout = layoutQuadrant(cells(), 3)

    const high = layout.cells.find((c) => c.business_fit === 5 && c.technical_fit === 5)
    const low = layout.cells.find((c) => c.business_fit === 1 && c.technical_fit === 1)
    expect(layout.cells).toHaveLength(25)
    // Business runs up, technical runs right.
    expect(high?.x).toBe(MARGIN + 4 * CELL)
    expect(high?.y).toBe(MARGIN)
    expect(low?.x).toBe(MARGIN)
    expect(low?.y).toBe(MARGIN + 4 * CELL)
  })

  it('puts the threshold line where the server says', () => {
    expect(layoutQuadrant(cells(), 3).threshold).toBe(MARGIN + 2 * CELL)
    expect(layoutQuadrant(cells(), 4).threshold).toBe(MARGIN + 3 * CELL)
  })

  it('reads the scale from the cells it is given', () => {
    const small = [1, 2, 3].flatMap((b) => [1, 2, 3].map((t) => ({ business_fit: b, technical_fit: t })))

    expect(scaleOf(small)).toEqual([1, 2, 3])
    expect(layoutQuadrant(small, 2).side).toBe(3 * CELL)
    expect(layoutQuadrant(cells(), 3).scale).toEqual(SCALE)
    expect(scaleOf([])).toEqual([])
  })

  it('never puts two cells on the same square', () => {
    const squares = new Set(layoutQuadrant(cells(), 3).cells.map((c) => `${c.x},${c.y}`))

    expect(squares.size).toBe(25)
  })
})
