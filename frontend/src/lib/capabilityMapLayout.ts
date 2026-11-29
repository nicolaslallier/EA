// The geometry of the capability map: a capability is a box, its children are
// boxes inside it, stacked; the roots sit side by side and wrap at the width.
//
// Pure and deterministic. The tree comes from the server, depth first with a
// `parent_id` on each node (docs/adr/0085): which capability holds which is its
// decision, read from the composition and aggregation links, not ours.

export const LEAF_WIDTH = 180
export const LEAF_HEIGHT = 52
export const HEADER = 26
export const PAD = 10
export const GAP = 12

export type CapabilityInput = { element_id: string; parent_id: string | null }
export type CapabilityBox = {
  id: string
  x: number
  y: number
  width: number
  height: number
  depth: number
  /** Holds other capabilities: its name is a header, its children below it. */
  parent: boolean
}
export type CapabilityLayout = { width: number; height: number; viewBox: string; boxes: CapabilityBox[] }

export function layoutCapabilityMap(nodes: readonly CapabilityInput[], width = 960): CapabilityLayout {
  const ids = new Set(nodes.map((n) => n.element_id))
  const children = new Map<string | null, string[]>()
  for (const n of nodes) {
    const parent = n.parent_id !== null && ids.has(n.parent_id) ? n.parent_id : null
    children.set(parent, [...(children.get(parent) ?? []), n.element_id])
  }

  const sizes = new Map<string, { width: number; height: number }>()
  function measure(id: string): { width: number; height: number } {
    const kids = children.get(id) ?? []
    if (kids.length === 0) {
      const size = { width: LEAF_WIDTH, height: LEAF_HEIGHT }
      sizes.set(id, size)
      return size
    }
    const inner = kids.map(measure)
    const size = {
      width: Math.max(...inner.map((s) => s.width)) + 2 * PAD,
      height: HEADER + inner.reduce((sum, s) => sum + s.height, 0) + GAP * (inner.length - 1) + PAD,
    }
    sizes.set(id, size)
    return size
  }
  const roots = children.get(null) ?? []
  roots.forEach(measure)

  const boxes: CapabilityBox[] = []
  function place(id: string, x: number, y: number, depth: number): void {
    const size = sizes.get(id)!
    const kids = children.get(id) ?? []
    boxes.push({ id, x, y, width: size.width, height: size.height, depth, parent: kids.length > 0 })
    let top = y + HEADER
    for (const kid of kids) {
      place(kid, x + PAD, top, depth + 1)
      top += sizes.get(kid)!.height + GAP
    }
  }

  const widest = Math.max(0, ...roots.map((id) => sizes.get(id)!.width))
  const canvas = Math.max(width, widest + 2 * GAP)
  let x = GAP
  let y = GAP
  let row = 0
  for (const id of roots) {
    const size = sizes.get(id)!
    if (x > GAP && x + size.width + GAP > canvas) {
      x = GAP
      y += row + GAP
      row = 0
    }
    place(id, x, y, 0)
    x += size.width + GAP
    row = Math.max(row, size.height)
  }
  const height = roots.length === 0 ? 2 * GAP : y + row + GAP
  // Depth first, as the server sent the nodes: a parent is drawn before what it holds.
  const order = new Map(nodes.map((n, i) => [n.element_id, i]))
  boxes.sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0))
  return { width: canvas, height, viewBox: `0 0 ${canvas} ${height}`, boxes }
}
