// The TIME words and colours: the quadrants and decisions are stored in English
// (docs/adr/0085), read in French here. Each fill states its own ink, as the
// layer colours do, so the dark theme cannot put pale text on a pale fill.
import type { Quadrant } from './usePortfolio'

export const QUADRANT_LABELS: Record<Quadrant, string> = {
  tolerate: 'Tolérer',
  invest: 'Investir',
  migrate: 'Migrer',
  eliminate: 'Éliminer',
}

export const QUADRANT_SWATCHES: Record<Quadrant, { fill: string; ink: string }> = {
  tolerate: { fill: '#fdf1c7', ink: '#24202b' },
  invest: { fill: '#d4edda', ink: '#24202b' },
  migrate: { fill: '#dbe8fa', ink: '#24202b' },
  eliminate: { fill: '#f8d7da', ink: '#24202b' },
}

export function quadrantLabel(quadrant: Quadrant | null | undefined): string {
  return quadrant ? QUADRANT_LABELS[quadrant] : '—'
}
