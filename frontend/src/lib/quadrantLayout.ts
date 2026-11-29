// The geometry of the TIME grid: business fit up, technical fit right, one
// square per pair of scores, and the threshold line where the server put it
// (docs/adr/0085). Pure: the quadrant of a square is the server's, not ours, and
// so is the scale — read from the cells the server sent, never restated here.

export const CELL = 72
export const MARGIN = 56

export type QuadrantCellInput = { business_fit: number; technical_fit: number }
export type PlacedCell<T> = T & { x: number; y: number; size: number }

export type QuadrantLayout<T> = {
  width: number
  height: number
  viewBox: string
  cells: Array<PlacedCell<T>>
  /** Every score of the scale, lowest first, as the cells carry it. */
  scale: number[]
  /** Where the line between "poor" and "good" fits runs, on both axes. */
  threshold: number
  /** The square the grid occupies. */
  left: number
  top: number
  side: number
}

/** The scores the cells cover, lowest first: the whole range between the extremes. */
export function scaleOf(cells: readonly QuadrantCellInput[]): number[] {
  const scores = cells.flatMap((cell) => [cell.business_fit, cell.technical_fit])
  if (scores.length === 0) {
    return []
  }
  const min = Math.min(...scores)
  const max = Math.max(...scores)
  return Array.from({ length: max - min + 1 }, (_, index) => min + index)
}

export function layoutQuadrant<T extends QuadrantCellInput>(cells: readonly T[], threshold: number): QuadrantLayout<T> {
  const scale = scaleOf(cells)
  const side = scale.length * CELL
  const min = scale[0] ?? 0
  const max = scale[scale.length - 1] ?? 0
  const placed = cells.map((cell) => ({
    ...cell,
    x: MARGIN + (cell.technical_fit - min) * CELL,
    y: MARGIN + (max - cell.business_fit) * CELL,
    size: CELL,
  }))
  const width = side + 2 * MARGIN
  return {
    width,
    height: width,
    viewBox: `0 0 ${width} ${width}`,
    cells: placed,
    scale,
    threshold: MARGIN + (threshold - min) * CELL,
    left: MARGIN,
    top: MARGIN,
    side,
  }
}
