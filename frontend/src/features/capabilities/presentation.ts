// How the capability map reads what the server decided: which level tints a box
// in each mode, and the number printed in it. Presentation only — no threshold.
import type { CapabilityNodeRead } from './useCapabilityMap'

export type MapMode = 'actuelle' | 'cible' | 'ecart'

export const MODES: ReadonlyArray<{ value: MapMode; label: string }> = [
  { value: 'actuelle', label: 'Maturité actuelle' },
  { value: 'cible', label: 'Maturité cible' },
  { value: 'ecart', label: 'Écart à la cible' },
]

export function levelOf(node: CapabilityNodeRead, mode: MapMode): number | null {
  if (mode === 'cible') return node.target_level
  if (mode === 'ecart') return node.gap_level
  return node.current_level
}

/** What a box says: the number its colour stands for, out of the server's `max`. */
export function valueOf(node: CapabilityNodeRead, mode: MapMode, max: number): string {
  if (mode === 'ecart') {
    if (node.gap === null) return 'écart —'
    return `écart ${node.gap > 0 ? '+' : ''}${node.gap}`
  }
  const value = mode === 'cible' ? node.target : node.current
  return `${mode === 'cible' ? 'cible' : 'actuelle'} ${value === null ? '—' : `${value}/${max}`}`
}
