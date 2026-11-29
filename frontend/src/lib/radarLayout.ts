// The geometry of the technology radar: concentric rings, one per status, and
// sectors, one per element type or category.
//
// Pure and deterministic, like `graphLayout.ts`: no randomness, so the same
// radar always draws the same way and is tested without mounting anything.
// The ring and the sector of a blip are the server's (docs/adr/0085); this
// module only says where on the page they are. Inside its cell (one ring of one
// sector) a blip's angle follows its index, so two blips never share a point.

export const RADAR_SIZE = 560
export const RADAR_MARGIN = 24

export type RadarInput = {
  rings: readonly string[]
  sectors: ReadonlyArray<{ key: string }>
  blips: ReadonlyArray<{ element_id: string; ring: number; sector: string }>
}

export type RingArc = { key: string; inner: number; outer: number }
export type SectorArc = { key: string; start: number; end: number; labelX: number; labelY: number }
export type PlacedBlip = { id: string; x: number; y: number }

export type RadarLayout = {
  width: number
  height: number
  viewBox: string
  cx: number
  cy: number
  radius: number
  rings: RingArc[]
  sectors: SectorArc[]
  blips: PlacedBlip[]
}

/** A point at `angle` (radians, clockwise from three o'clock, as SVG draws) and distance `r`. */
export function pointAt(cx: number, cy: number, r: number, angle: number): { x: number; y: number } {
  return { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) }
}

export function layoutRadar(input: RadarInput, size = RADAR_SIZE): RadarLayout {
  const cx = size / 2
  const cy = size / 2
  const radius = size / 2 - RADAR_MARGIN
  const step = radius / Math.max(1, input.rings.length)
  const rings = input.rings.map((key, index) => ({
    key,
    inner: index * step,
    outer: index === input.rings.length - 1 ? radius : (index + 1) * step,
  }))
  const span = (2 * Math.PI) / Math.max(1, input.sectors.length)
  const sectors = input.sectors.map((sector, index) => {
    const start = index * span
    const end = index === input.sectors.length - 1 ? 2 * Math.PI : (index + 1) * span
    const label = pointAt(cx, cy, radius + RADAR_MARGIN / 2, (start + end) / 2)
    return { key: sector.key, start, end, labelX: label.x, labelY: label.y }
  })
  const sectorIndex = new Map(sectors.map((sector, index) => [sector.key, index]))

  // The blips of one cell, in the order the server sent them (by name).
  const cells = new Map<string, string[]>()
  for (const blip of input.blips) {
    const key = `${blip.sector}/${blip.ring}`
    cells.set(key, [...(cells.get(key) ?? []), blip.element_id])
  }

  const blips: PlacedBlip[] = []
  for (const blip of input.blips) {
    const sector = sectors[sectorIndex.get(blip.sector) ?? 0]
    const ring = rings[Math.min(Math.max(blip.ring, 0), rings.length - 1)]
    if (!sector || !ring) {
      continue
    }
    const members = cells.get(`${blip.sector}/${blip.ring}`) ?? [blip.element_id]
    const index = members.indexOf(blip.element_id)
    const angle = sector.start + ((index + 1) * (sector.end - sector.start)) / (members.length + 1)
    // Two radii alternate, so neighbours in a crowded cell are not on one arc.
    const depth = members.length > 1 && index % 2 === 1 ? 0.65 : 0.4
    const r = ring.inner + (ring.outer - ring.inner) * (ring.inner === 0 ? 0.3 + depth : depth + 0.1)
    const point = pointAt(cx, cy, r, angle)
    blips.push({ id: blip.element_id, x: point.x, y: point.y })
  }

  return { width: size, height: size, viewBox: `0 0 ${size} ${size}`, cx, cy, radius, rings, sectors, blips }
}

/** The SVG path of one ring of one sector: an annular wedge. */
export function wedgePath(cx: number, cy: number, inner: number, outer: number, start: number, end: number): string {
  const large = end - start > Math.PI ? 1 : 0
  const a = pointAt(cx, cy, outer, start)
  const b = pointAt(cx, cy, outer, end)
  const c = pointAt(cx, cy, inner, end)
  const d = pointAt(cx, cy, inner, start)
  const f = (n: number) => n.toFixed(2)
  if (end - start >= 2 * Math.PI - 1e-9) {
    // A full circle cannot be one arc: two half-circles each way.
    const m = pointAt(cx, cy, outer, start + Math.PI)
    const n = pointAt(cx, cy, inner, start + Math.PI)
    return (
      `M ${f(a.x)} ${f(a.y)} A ${f(outer)} ${f(outer)} 0 1 1 ${f(m.x)} ${f(m.y)} ` +
      `A ${f(outer)} ${f(outer)} 0 1 1 ${f(a.x)} ${f(a.y)} ` +
      (inner > 0
        ? `M ${f(d.x)} ${f(d.y)} A ${f(inner)} ${f(inner)} 0 1 0 ${f(n.x)} ${f(n.y)} A ${f(inner)} ${f(inner)} 0 1 0 ${f(d.x)} ${f(d.y)} Z`
        : 'Z')
    )
  }
  return (
    `M ${f(a.x)} ${f(a.y)} A ${f(outer)} ${f(outer)} 0 ${large} 1 ${f(b.x)} ${f(b.y)} ` +
    `L ${f(c.x)} ${f(c.y)} A ${f(inner)} ${f(inner)} 0 ${large} 0 ${f(d.x)} ${f(d.y)} Z`
  )
}
