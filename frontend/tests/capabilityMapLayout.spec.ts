import { describe, expect, it } from 'vitest'

import { layoutCapabilityMap, type CapabilityInput } from '../src/lib/capabilityMapLayout'

function node(id: string, parent: string | null = null): CapabilityInput {
  return { element_id: id, parent_id: parent }
}

describe('layoutCapabilityMap', () => {
  it('nests children inside their parent', () => {
    const layout = layoutCapabilityMap([node('root'), node('a', 'root'), node('b', 'root'), node('c', 'a')])
    const box = new Map(layout.boxes.map((b) => [b.id, b]))

    for (const [child, parent] of [['a', 'root'], ['b', 'root'], ['c', 'a']]) {
      const inner = box.get(child)!
      const outer = box.get(parent)!
      expect(inner.x).toBeGreaterThan(outer.x)
      expect(inner.y).toBeGreaterThan(outer.y)
      expect(inner.x + inner.width).toBeLessThan(outer.x + outer.width)
      expect(inner.y + inner.height).toBeLessThan(outer.y + outer.height)
    }
  })

  it('keeps every box inside the canvas', () => {
    const many = Array.from({ length: 30 }, (_, i) => node(`r${i}`))
    const layout = layoutCapabilityMap([...many, node('deep', 'r0'), node('deeper', 'deep')], 600)

    for (const b of layout.boxes) {
      expect(b.x).toBeGreaterThanOrEqual(0)
      expect(b.y).toBeGreaterThanOrEqual(0)
      expect(b.x + b.width).toBeLessThanOrEqual(layout.width)
      expect(b.y + b.height).toBeLessThanOrEqual(layout.height)
    }
  })

  it('does not overlap two roots', () => {
    const layout = layoutCapabilityMap([node('a'), node('b'), node('c')], 400)
    const roots = layout.boxes

    for (const one of roots) {
      for (const other of roots) {
        if (one === other) continue
        const apart =
          one.x + one.width <= other.x ||
          other.x + other.width <= one.x ||
          one.y + one.height <= other.y ||
          other.y + other.height <= one.y
        expect(apart).toBe(true)
      }
    }
  })

  it('draws the same map twice the same way', () => {
    const input = [node('a'), node('b', 'a')]

    expect(layoutCapabilityMap(input)).toEqual(layoutCapabilityMap(input))
  })

  it('marks a box that holds others as a parent', () => {
    const layout = layoutCapabilityMap([node('a'), node('b', 'a')])

    expect(layout.boxes.map((b) => [b.id, b.parent])).toEqual([
      ['a', true],
      ['b', false],
    ])
  })
})
