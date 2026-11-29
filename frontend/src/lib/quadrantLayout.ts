// The geometry of the TIME grid: business fit up, technical fit right, one
// square per pair of scores (1..5), and the threshold line where the server put
// it (docs/adr/0085). Pure: the quadrant of a square is the server's, not ours.

export const CELL = 72
export const MARGIN = 56
export const SCALE = [1, 2, 3, 4, 5] as const

export type QuadrantCellInput = { business_fit: number; technical_fit: number }
export type PlacedCell<T> = T & { x: number; y: number; size: number }

export type QuadrantLayout<T> = {
  width: number
  height: number
  viewBox: string
  cells: Array<PlacedCell<T>>
  /** Where the line between "poor" and "good" fits runs, on both axes. */
  threshold: number
  /** The square the grid occupies. */
  left: number
  top: number
  side: number
}

export function layoutQuadrant<T extends QuadrantCellInput>(cells: readonly T[], threshold: number): QuadrantLayout<T> {
  const side = SCALE.length * CELL
  const max = SCALE[SCALE.length - 1]
  const min = SCALE[0]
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
    threshold: MARGIN + (threshold - min) * CELL,
    left: MARGIN,
    top: MARGIN,
    side,
  }
}
