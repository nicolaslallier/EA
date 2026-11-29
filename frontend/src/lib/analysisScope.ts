// The scope of an analysis, as the URL holds it: `?package=` or `?query=`,
// never both (the API refuses both, docs/adr/0056). One select value stands for
// either — `pkg:<id>` or `q:<id>` — so a screen offers them in one control.
import type { LocationQuery } from 'vue-router'

export type AnalysisScope = { package_id?: string; query_id?: string }

function one(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

/** What the API is asked with: the package wins if a hand-written URL names both. */
export function scopeOf(query: LocationQuery): AnalysisScope {
  const pkg = one(query.package)
  if (pkg) {
    return { package_id: pkg }
  }
  const saved = one(query.query)
  return saved ? { query_id: saved } : {}
}

/** The select value of the scope in the URL: `pkg:<id>`, `q:<id>`, or '' for the whole model. */
export function scopeValue(query: LocationQuery): string {
  const scope = scopeOf(query)
  if (scope.package_id) {
    return `pkg:${scope.package_id}`
  }
  return scope.query_id ? `q:${scope.query_id}` : ''
}

/** The URL parameters a select value stands for; both keys always present, to clear the other. */
export function scopeParams(value: string): { package: string | undefined; query: string | undefined } {
  if (value.startsWith('pkg:')) {
    return { package: value.slice(4), query: undefined }
  }
  if (value.startsWith('q:')) {
    return { package: undefined, query: value.slice(2) }
  }
  return { package: undefined, query: undefined }
}
