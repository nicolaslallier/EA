import { describe, expect, it } from 'vitest'

import { layoutRadar, type RadarInput } from '../src/lib/radarLayout'

const RINGS = ['emerging', 'standard', 'contained', 'retired']

function radar(blips: Array<[string, number, string]>, sectors = ['system_software', 'technology_service']): RadarInput {
  return {
    rings: RINGS,
    sectors: sectors.map((key) => ({ key })),
    blips: blips.map(([id, ring, sector]) => ({ element_id: id, ring, sector })),
  }
}

function polar(layout: ReturnType<typeof layoutRadar>, x: number, y: number) {
  const dx = x - layout.cx
  const dy = y - layout.cy
  const angle = (Math.atan2(dy, dx) + 2 * Math.PI) % (2 * Math.PI)
  return { r: Math.hypot(dx, dy), angle }
}

describe('layoutRadar', () => {
  it('places a blip inside its ring and its sector', () => {
    const layout = layoutRadar(radar([['a', 2, 'technology_service']]))
    const [blip] = layout.blips
    const { r, angle } = polar(layout, blip.x, blip.y)
    const ring = layout.rings[2]
    const sector = layout.sectors[1]

    expect(r).toBeGreaterThan(ring.inner)
    expect(r).toBeLessThan(ring.outer)
    expect(angle).toBeGreaterThan(sector.start)
    expect(angle).toBeLessThan(sector.end)
  })

  it('draws the same radar twice the same way', () => {
    const input = radar([
      ['a', 0, 'system_software'],
      ['b', 3, 'technology_service'],
    ])

    expect(layoutRadar(input)).toEqual(layoutRadar(input))
  })

  it('never puts two blips on the same point', () => {
    const many = Array.from({ length: 40 }, (_, i) => [`b${i}`, i % 2, 'system_software'] as [string, number, string])
    const layout = layoutRadar(radar(many))

    const points = new Set(layout.blips.map((b) => `${b.x.toFixed(2)},${b.y.toFixed(2)}`))
    expect(points.size).toBe(40)
  })

  it('draws one ring per status, innermost first', () => {
    const layout = layoutRadar(radar([]))

    expect(layout.rings.map((r) => r.key)).toEqual(RINGS)
    expect(layout.rings[0].inner).toBe(0)
    expect(layout.rings[3].outer).toBe(layout.radius)
  })

  it('covers the circle with the sectors', () => {
    const layout = layoutRadar(radar([]))

    expect(layout.sectors[0].start).toBe(0)
    expect(layout.sectors.at(-1)?.end).toBeCloseTo(2 * Math.PI)
  })

  it('keeps a category spelled like a type in its own sector', () => {
    const layout = layoutRadar(
      radar(
        [
          ['jar', 1, 'type:artifact'],
          ['kafka', 1, 'category:artifact'],
        ],
        ['type:artifact', 'category:artifact'],
      ),
    )

    expect(layout.sectors.map((s) => s.key)).toEqual(['type:artifact', 'category:artifact'])
    const [jar, kafka] = layout.blips.map((b) => polar(layout, b.x, b.y).angle)
    expect(jar).toBeLessThan(layout.sectors[0].end)
    expect(kafka).toBeGreaterThan(layout.sectors[1].start)
  })

  it('keeps every blip inside the canvas', () => {
    const layout = layoutRadar(radar([['a', 3, 'system_software']]))

    for (const blip of layout.blips) {
      expect(blip.x).toBeGreaterThan(0)
      expect(blip.x).toBeLessThan(layout.width)
      expect(blip.y).toBeGreaterThan(0)
      expect(blip.y).toBeLessThan(layout.height)
    }
  })
})
