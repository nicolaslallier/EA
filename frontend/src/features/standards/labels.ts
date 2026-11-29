// The radar's words: the statuses are stored in English (docs/adr/0085) and
// read in French here. A translation table, not a rule: the order of the rings
// is the server's.
export const STATUS_LABELS: Record<string, string> = {
  emerging: 'Émergent',
  standard: 'Standard',
  contained: 'Contenu',
  retired: 'Retiré',
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status
}
