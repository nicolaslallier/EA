import { vi } from 'vitest'

import type { components } from '../../src/api/schema'
import { emptyQuery } from '../../src/features/search/queryState'

type ElementRead = components['schemas']['ElementRead']
type RelationshipRead = components['schemas']['RelationshipRead']
type CoverageRead = components['schemas']['CoverageRead']
type RequirementTraceRead = components['schemas']['RequirementTraceRead']
type FindingRead = components['schemas']['FindingRead']
type QualityReportRead = components['schemas']['QualityReportRead']
type AggregateRead = components['schemas']['AggregateRead']
type HeatmapRead = components['schemas']['HeatmapRead']
type MatrixRead = components['schemas']['MatrixRead']
type MatrixCellDetailRead = components['schemas']['MatrixCellDetailRead']
type PackageRead = components['schemas']['PackageRead']
type DocumentSummaryRead = components['schemas']['DocumentSummaryRead']
type DocumentRead = components['schemas']['DocumentRead']
type SubnetRead = components['schemas']['SubnetRead']
type SubnetDetailRead = components['schemas']['SubnetDetailRead']
type AddressRead = components['schemas']['AddressRead']
type AddressLocationRead = components['schemas']['AddressLocationRead']
type FileRead = components['schemas']['FileRead']
type FileMetadataRead = components['schemas']['FileMetadataRead']
type FileListingRead = components['schemas']['FileListingRead']
type SavedQueryRead = components['schemas']['SavedQueryRead']
type ImportReportRead = components['schemas']['ImportReportRead']
type SavedQuerySummaryRead = components['schemas']['SavedQuerySummaryRead']
type PlateauRead = components['schemas']['PlateauRead']
type RoadmapRead = components['schemas']['RoadmapRead']
type RoadmapItemRead = components['schemas']['RoadmapItemRead']

/** A route the stubbed backend answers, matched on method and path. */
export type Route = {
  method?: string
  path: string
  status?: number
  body?: unknown
  /** Extra response headers (`Retry-After`, `Content-Disposition`…). */
  headers?: Record<string, string>
}

export type RecordedCall = { method: string; url: URL; body: unknown }

/**
 * Stand in for the backend.
 *
 * The generated client goes through `globalThis.fetch`, so stubbing it covers
 * the real request the component makes — the URL, the query string and the
 * body — rather than a mocked module that would let a wrong URL pass.
 */
/** What a recorded call carries in place of an unreadable multipart body. */
export const MULTIPART = '[multipart/form-data]'

function isMultipart(request: Request): boolean {
  return (request.headers.get('content-type') ?? '').startsWith('multipart/form-data')
}

export function stubApi(routes: Route[]): RecordedCall[] {
  const calls: RecordedCall[] = []

  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(input, init)
      const url = new URL(request.url)
      // The body is read from a clone so the recorded call never consumes the
      // stream the client itself is about to send.
      //
      // An upload is `multipart/form-data`, and only the fact that it *is* one
      // is recorded. Reading it back is not possible here: jsdom installs its
      // own `File` and `Blob`, Node's multipart machinery refuses to serialise
      // or parse them, and the bytes this environment produces are not the
      // ones a browser sends. What goes in the form is asserted directly
      // instead, on `markdownForm` — see `useElementDocuments.spec.ts`.
      const body = request.body
        ? isMultipart(request)
          ? MULTIPART
          : await request.clone().json()
        : undefined
      calls.push({ method: request.method, url, body })

      const route = routes.find(
        (candidate) =>
          (candidate.method ?? 'GET') === request.method && candidate.path === url.pathname,
      )
      if (!route) {
        throw new TypeError(`no stub for ${request.method} ${url.pathname}`)
      }
      const status = route.status ?? 200
      if (status === 204) {
        return new Response(null, { status, headers: route.headers })
      }
      return new Response(JSON.stringify(route.body ?? {}), {
        status,
        headers: { 'content-type': 'application/json', ...route.headers },
      })
    }),
  )

  return calls
}

/** A request held open by `deferApi` until the test answers it. */
export type HeldCall = RecordedCall & {
  /** Answer this request now, as the backend would. */
  answer: (body: unknown, status?: number) => void
  /** Whether the client gave up on it before it was answered. */
  aborted: () => boolean
}

/**
 * Stand in for a backend whose answers arrive when the test says so.
 *
 * `stubApi` answers every request at once, in the order they were sent, which
 * is exactly the case a race never happens in. Here each request waits, so a
 * spec can answer the second before the first — what a slow traversal next to
 * a fast one does on a real network. A request whose signal is aborted rejects
 * with the reason, as `fetch` does, and nothing answers it afterwards.
 */
export function deferApi(): HeldCall[] {
  const calls: HeldCall[] = []

  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(input, init)
      return new Promise<Response>((resolve, reject) => {
        // `abort()` without an argument always rejects with a DOMException, and
        // a request already aborted never fires the event: `fetch` rejects it
        // at once.
        if (request.signal.aborted) {
          reject(request.signal.reason as Error)
        }
        request.signal.addEventListener('abort', () => reject(request.signal.reason as Error))
        calls.push({
          method: request.method,
          url: new URL(request.url),
          body: undefined,
          aborted: () => request.signal.aborted,
          answer: (body, status = 200) =>
            resolve(
              new Response(JSON.stringify(body), {
                status,
                headers: { 'content-type': 'application/json' },
              }),
            ),
        })
      })
    }),
  )

  return calls
}

/** A plateau as `/plateaus` returns it. */
export function aPlateau(overrides: Partial<PlateauRead> = {}): PlateauRead {
  return {
    id: 'cccccccc-1111-4111-8111-111111111111',
    name: 'As-Is',
    valid_from: '2024-01-01',
    valid_until: null,
    member_count: 0,
    ...overrides,
  }
}

/** One thing on the roadmap, as `/roadmap` returns it: undated unless told otherwise. */
export function aRoadmapItem(overrides: Partial<RoadmapItemRead> = {}): RoadmapItemRead {
  return {
    id: 'dddddddd-1111-4111-8111-111111111111',
    name: 'Migration',
    element_type: 'work_package',
    valid_from: null,
    valid_until: null,
    dated: Boolean(overrides.valid_from ?? overrides.valid_until),
    plateau_ids: [],
    ...overrides,
  }
}

/** The roadmap as `/roadmap` returns it. */
export function aRoadmap(overrides: Partial<RoadmapRead> = {}): RoadmapRead {
  return {
    items: [],
    edges: [],
    window_from: null,
    window_to: null,
    window_truncated: false,
    data_from: null,
    data_to: null,
    ...overrides,
  }
}

/** An element as the API returns it, with only the interesting fields spelled out. */
export function anElement(overrides: Partial<ElementRead> = {}): ElementRead {
  return {
    id: '11111111-1111-4111-8111-111111111111',
    element_type: 'application_component',
    layer: 'application',
    aspect: 'active_structure',
    name: 'Facturation',
    description: '',
    documentation: '',
    properties: {},
    stereotypes: [],
    package_id: null,
    created_at: '2026-09-07T12:00:00Z',
    updated_at: '2026-09-07T12:00:00Z',
    approval_state: 'draft',
    locked: false,
    approved_by: null,
    approved_at: null,
    revision: 1,
    allowed_transitions: [],
    frozen_by: null,
    ...overrides,
  }
}

/** A package as `GET /packages` returns it — no children, no elements, at the root. */
export function aPackage(overrides: Partial<PackageRead> = {}): PackageRead {
  return {
    id: 'aaaaaaaa-0000-4000-8000-00000000f001',
    parent_id: null,
    name: 'Finance',
    description: '',
    path: 'Finance',
    element_count: 0,
    diagram_count: 0,
    child_count: 0,
    frozen_by: null,
    allowed_actions: [],
    frozen_version: null,
    created_at: '2026-10-10T12:00:00Z',
    updated_at: '2026-10-10T12:00:00Z',
    ...overrides,
  }
}

export function aPage(items: ElementRead[], total = items.length) {
  return { items, total, limit: 25, offset: 0 }
}

/** A relationship as the API returns it, defaulting to a legal serving link. */
export function aRelationship(overrides: Partial<RelationshipRead> = {}): RelationshipRead {
  return {
    id: '99999999-9999-4999-8999-999999999999',
    relationship_type: 'serving',
    source_id: 'aaaaaaaa-1111-4111-8111-111111111111',
    target_id: 'bbbbbbbb-2222-4222-8222-222222222222',
    source_type: 'application_service',
    target_type: 'business_process',
    name: '',
    access_type: null,
    directed: false,
    properties: {},
    created_at: '2026-09-07T12:00:00Z',
    ...overrides,
  }
}

/** The sub-graph shape every traversal and the relations endpoint return. */
export function aGraph(elements: ElementRead[], relationships: RelationshipRead[]) {
  return { elements, relationships }
}

export const METAMODEL = {
  element_types: [
    {
      value: 'application_component',
      label: 'Application Component',
      layer: 'application',
      aspect: 'active_structure',
    },
    {
      value: 'business_process',
      label: 'Business Process',
      layer: 'business',
      aspect: 'behavior',
    },
  ],
  relationship_types: [
    {
      value: 'serving',
      category: 'dependency',
      strength: 6,
      impact_follows_direction: true,
    },
    {
      value: 'composition',
      category: 'structural',
      strength: 10,
      impact_follows_direction: false,
    },
  ],
  layers: ['business', 'application'],
}

/** One row of the metamodel matrix, as `/metamodel/matrix` returns it. */
export function aMatrix(
  source: string,
  rules: Record<string, string[]>,
): { source: string; rules: { target: string; relationships: string[] }[] } {
  return {
    source,
    rules: Object.entries(rules).map(([target, relationships]) => ({
      target,
      relationships,
    })),
  }
}

/** One attached markdown file, as a listing returns it — no content. */
export function aDocumentSummary(
  overrides: Partial<DocumentSummaryRead> = {},
): DocumentSummaryRead {
  return {
    id: 'dddddddd-1111-4111-8111-111111111111',
    element_id: '11111111-1111-4111-8111-111111111111',
    filename: 'runbook.md',
    byte_size: 42,
    created_at: '2026-09-07T12:00:00Z',
    updated_at: '2026-09-07T12:00:00Z',
    ...overrides,
  }
}

/** The same document with its markdown, as `GET /documents/{id}` returns it. */
export function aDocument(overrides: Partial<DocumentRead> = {}): DocumentRead {
  return { ...aDocumentSummary(), content: '# Runbook\n', ...overrides }
}

/** A picked file, as the browser hands one to a change handler. */
export function aFile(name = 'runbook.md', content = '# Runbook\n'): File {
  return new File([content], name, { type: 'text/markdown' })
}

/** A declared subnet, as `/ipam/subnets` returns it — counts, never a percentage. */
export function aSubnet(overrides: Partial<SubnetRead> = {}): SubnetRead {
  return {
    element_id: 'cccccccc-1111-4111-8111-111111111111',
    name: 'DMZ',
    description: '',
    cidr: '10.0.1.0/24',
    vrf: 'default',
    version: 4,
    capacity: 254,
    reserved: 0,
    used: 0,
    free: 254,
    reservations: '',
    ...overrides,
  }
}

/** One assigned address, with the element answering on it. */
export function anAddress(overrides: Partial<AddressRead> = {}): AddressRead {
  return {
    address: '10.0.1.12',
    vrf: 'default',
    version: 4,
    element_id: '11111111-1111-4111-8111-111111111111',
    element_name: 'srv-app-01',
    element_type: 'application_component',
    subnet_id: 'cccccccc-1111-4111-8111-111111111111',
    ...overrides,
  }
}

/** A subnet with its occupants, as `/ipam/subnets/{id}` returns it. */
export function aSubnetDetail(
  subnet: SubnetRead = aSubnet(),
  addresses: AddressRead[] = [],
  nextFree: string | null = '10.0.1.1',
): SubnetDetailRead {
  return { subnet, addresses, next_free: nextFree }
}

/** What an address lookup answers with: the holder, and what it is wired to. */
export function anAddressLocation(
  address: AddressRead = anAddress(),
  elements: ElementRead[] = [],
  relationships: RelationshipRead[] = [],
): AddressLocationRead {
  return { address, graph: { elements, relationships } }
}

/** What the catalogue knows about one file — see docs/adr/0039. */
export function aFileRecord(overrides: Partial<FileMetadataRead> = {}): FileMetadataRead {
  return {
    title: '',
    description: '',
    tags: [],
    uploaded_by: 'nicolas',
    sha256: 'a'.repeat(64),
    created_at: '2026-09-15T12:00:00Z',
    updated_at: '2026-09-15T12:00:00Z',
    ...overrides,
  }
}

/**
 * One file of the bucket, as a listing or an upload describes it.
 *
 * `metadata` defaults to a record, because every file this API stored has one;
 * pass `{ metadata: null }` for a file written straight into the bucket.
 */
export function aStoredFile(overrides: Partial<FileRead> = {}): FileRead {
  return {
    key: 'inbox/notes.md',
    name: 'notes.md',
    size: 2048,
    last_modified: '2026-09-15T12:00:00Z',
    content_type: 'text/markdown',
    metadata: aFileRecord(),
    ...overrides,
  }
}

/** One folder of the bucket, as `GET /files` returns it. */
export function aListing(overrides: Partial<FileListingRead> = {}): FileListingRead {
  return { prefix: '', folders: [], files: [], truncated: false, ...overrides }
}
/** A saved query as `GET /queries` lists it — no filter in it. */
export function aSavedQuerySummary(
  overrides: Partial<SavedQuerySummaryRead> = {},
): SavedQuerySummaryRead {
  return {
    id: 'qqqqqqqq-1111-4111-8111-111111111111',
    name: 'Les noeuds',
    description: '',
    created_by: 'nicolas',
    created_at: '2026-10-10T12:00:00Z',
    updated_at: '2026-10-10T12:00:00Z',
    ...overrides,
  }
}

/** The same query opened — with its filter. */
export function aSavedQuery(overrides: Partial<SavedQueryRead> = {}): SavedQueryRead {
  return { ...aSavedQuerySummary(), query: emptyQuery(), ...overrides }
}

type AuditEventRead = components['schemas']['AuditEventRead']

/** One line of the audit trail, as `GET /audit` returns it. */
export function anAuditEvent(overrides: Partial<AuditEventRead> = {}): AuditEventRead {
  return {
    id: '11111111-1111-4111-8111-111111111111',
    at: '2026-10-10T12:00:00Z',
    actor_sub: 'editor-1',
    actor_name: 'editor',
    action: 'element.updated',
    entity_kind: 'element',
    entity_id: '22222222-2222-4222-8222-222222222222',
    before: { name: 'db-01' },
    after: { name: 'db-02' },
    request_id: 'req-1',
    channel: 'http',
    correlation: null,
    changes: [{ field: 'name', before: 'db-01', after: 'db-02' }],
    ...overrides,
  }
}

type BaselineRead = components['schemas']['BaselineRead']
type BaselineDiffRead = components['schemas']['BaselineDiffRead']
type RestoreRead = components['schemas']['RestoreRead']
type RestorePlanRead = components['schemas']['RestorePlanRead']

/** A baseline, as `GET /baselines` returns it. */
export function aBaseline(overrides: Partial<BaselineRead> = {}): BaselineRead {
  return {
    id: '33333333-3333-4333-8333-333333333333',
    name: 'Avant migration',
    description: '',
    created_by: 'editor',
    created_at: '2026-10-10T12:00:00Z',
    element_count: 12,
    relationship_count: 20,
    box_count: 5,
    scope_package_id: null,
    scope_path: null,
    ...overrides,
  }
}

/** What separates a baseline from the model: nothing, unless a spec says. */
export function aDiff(overrides: Partial<BaselineDiffRead> = {}): BaselineDiffRead {
  return {
    elements_added: [],
    elements_removed: [],
    elements_modified: [],
    relationships_added: [],
    relationships_removed: [],
    relationships_modified: [],
    ...overrides,
  }
}

/** A restoration plan that changes nothing, unless a spec says. */
export function aRestorePlan(overrides: Partial<RestorePlanRead> = {}): RestorePlanRead {
  return {
    elements_to_create: 0,
    elements_to_update: 0,
    elements_to_delete: 0,
    relationships_to_create: 0,
    relationships_to_delete: 0,
    relationships_cascaded: 0,
    boxes_to_restore: 0,
    documents_lost: 0,
    boxes_lost: 0,
    created: [],
    updated: [],
    deleted: [],
    warning_count: 0,
    warnings: [],
    blocked_count: 0,
    blocked: [],
    is_blocked: false,
    kept_moved_in_count: 0,
    kept_moved_in: [],
    frozen_by: null,
    ...overrides,
  }
}

/** The answer to `POST /baselines/{id}/restore`. */
export function aRestore(
  plan: Partial<RestorePlanRead> = {},
  overrides: Partial<RestoreRead> = {},
): RestoreRead {
  return {
    applied: false,
    digest: 'a'.repeat(64),
    plan: aRestorePlan(plan),
    ...overrides,
  }
}

/** The report of an import: three elements to create, nothing else, unless a spec says. */
export function aReport(overrides: Partial<ImportReportRead> = {}): ImportReportRead {
  const none = { created: 0, reused: 0, rejected: 0, ignored: 0 }
  return {
    dry_run: true,
    applied: false,
    format: 'archimate-xml',
    sha256: 'a.xml:1',
    duration_ms: 12,
    issue_count: 0,
    counts: {
      elements: { ...none, created: 3 },
      relationships: { ...none },
      packages: { ...none },
      views: { ...none },
    },
    issues: [],
    truncated: false,
    ...overrides,
  }
}

/** One line of that report: a refused relationship, unless a spec says. */
export function anIssue(overrides: Partial<ImportReportRead['issues'][number]> = {}) {
  return {
    severity: 'error' as const,
    code: 'relationship_not_allowed',
    message: 'not allowed',
    source_id: 'r-1',
    line: null,
    path: null,
    ...overrides,
  }
}

/** A grid as `POST /matrix` returns it — two rows, two columns, one link. */
export function aGrid(overrides: Partial<MatrixRead> = {}): MatrixRead {
  return {
    rows: [
      { id: 'aaaaaaaa-1111-4111-8111-111111111111', name: 'Invoice API', element_type: 'application_service', layer: 'application' },
      { id: 'cccccccc-3333-4333-8333-333333333333', name: 'Billing', element_type: 'application_component', layer: 'application' },
    ],
    cols: [
      { id: 'bbbbbbbb-2222-4222-8222-222222222222', name: 'Order to cash', element_type: 'business_process', layer: 'business' },
    ],
    rows_total: 2,
    cols_total: 1,
    truncated: false,
    cells: [
      {
        source_id: 'aaaaaaaa-1111-4111-8111-111111111111',
        target_id: 'bbbbbbbb-2222-4222-8222-222222222222',
        links: [aRelationship()],
      },
    ],
    blocked: [],
    ...overrides,
  }
}

/** One cell as `GET /matrix/cell` returns it. */
export function aCellDetail(overrides: Partial<MatrixCellDetailRead> = {}): MatrixCellDetailRead {
  return {
    source_id: 'aaaaaaaa-1111-4111-8111-111111111111',
    target_id: 'bbbbbbbb-2222-4222-8222-222222222222',
    links: [aRelationship()],
    allowed: ['serving', 'association'],
    ...overrides,
  }
}


/** One finding, as `GET /quality` returns it. */
export function aFinding(overrides: Partial<FindingRead> = {}): FindingRead {
  return {
    rule: 'orphan',
    severity: 'warning',
    element_id: '11111111-1111-4111-8111-111111111111',
    element_name: 'Facturation',
    related_id: null,
    related_name: null,
    message: "« Facturation » n'est relié à aucun élément.",
    fix_hint: '/elements?element=11111111-1111-4111-8111-111111111111',
    ...overrides,
  }
}

/** A report with a count per rule — zeros included, like the API. */
export function aQualityReport(
  findings: FindingRead[] = [aFinding()],
  overrides: Partial<QualityReportRead> = {},
): QualityReportRead {
  const rules = ['orphan', 'duplicate_probable', 'naming', 'missing_property', 'no_description', 'inconsistent_relationship', 'unreadable_property'] as const
  const severity = { orphan: 'warning', duplicate_probable: 'warning', naming: 'info', missing_property: 'warning', no_description: 'info', inconsistent_relationship: 'error', unreadable_property: 'info' } as const
  return {
    total: findings.length,
    counts: rules.map((rule) => ({
      rule,
      severity: severity[rule],
      count: findings.filter((finding) => finding.rule === rule).length,
    })),
    findings,
    next_cursor: null,
    partial: false,
    ...overrides,
  }
}


/** An aggregate as `GET /analytics/aggregate` returns it. */
export function anAggregate(overrides: Partial<AggregateRead> = {}): AggregateRead {
  return {
    by: 'layer',
    metric: 'count',
    property_key: null,
    total: 3,
    unreadable: 0,
    truncated: false,
    buckets: [
      { key: 'business', count: 1, value: 1, level: 0 },
      { key: 'technology', count: 2, value: 2, level: 4 },
    ],
    ...overrides,
  }
}

/** A heat map as `GET /analytics/heatmap` returns it. */
export function aHeatmap(overrides: Partial<HeatmapRead> = {}): HeatmapRead {
  return {
    rows_by: 'layer',
    cols_by: 'property:lifecycle',
    rows: ['business', 'technology'],
    cols: ['en production', 'retiré', '__unset__'],
    metric: 'count',
    property_key: null,
    total: 3,
    unreadable: 0,
    truncated: false,
    cells: [
      { row: 'business', col: 'retiré', count: 1, value: 1, level: 0 },
      { row: 'technology', col: 'en production', count: 2, value: 2, level: 4 },
    ],
    ...overrides,
  }
}


export function aTrace(overrides: Partial<RequirementTraceRead> = {}): RequirementTraceRead {
  return {
    id: 'aaaaaaaa-1111-4111-8111-111111111111',
    element_type: 'requirement',
    name: 'Chiffrer les données',
    identifier: 'REQ-1',
    status: 'approved',
    priority: 'must',
    gap: 'design',
    verification: 'unverified',
    designed_by: [],
    tested_by: [],
    ...overrides,
  }
}

export function aCoverage(
  requirements: RequirementTraceRead[] = [aTrace()],
  overrides: Partial<CoverageRead> = {},
): CoverageRead {
  return {
    total: requirements.length,
    active: requirements.length,
    designed: 0,
    verified: 0,
    failing: 0,
    unverified: 0,
    design_rate: requirements.length === 0 ? null : 0,
    verification_rate: requirements.length === 0 ? null : 0,
    by_status: { proposed: 0, approved: requirements.length, implemented: 0, verified: 0, rejected: 0, unset: 0 },
    by_priority: { must: requirements.length, should: 0, could: 0, unset: 0 },
    requirements,
    ...overrides,
  }
}

type ViewpointRead = components['schemas']['ViewpointRead']

/** Two viewpoints of Appendix C, as `/metamodel/viewpoints` serves them (docs/adr/0081). */
export const VIEWPOINTS: ViewpointRead[] = [
  {
    id: 'organization',
    name: 'Organization',
    category: 'composition',
    stakeholders: ['enterprise architects', 'managers'],
    concerns: ['identification of competencies, authority, and responsibilities'],
    element_types: ['business_actor', 'business_role', 'location', 'grouping', 'junction'],
    relationship_types: ['composition', 'aggregation', 'assignment', 'association'],
  },
  {
    id: 'application_cooperation',
    name: 'Application Cooperation',
    category: 'cooperation',
    stakeholders: ['application architects'],
    concerns: ['relationships and dependencies between applications'],
    element_types: ['application_component', 'application_service', 'grouping', 'junction'],
    relationship_types: ['serving', 'flow', 'association'],
  },
]

type RadarRead = components['schemas']['RadarRead']
type CapabilityMapRead = components['schemas']['CapabilityMapRead']
type CapabilityNodeRead = components['schemas']['CapabilityNodeRead']
type PortfolioRead = components['schemas']['PortfolioRead']
type PortfolioApplicationRead = components['schemas']['PortfolioApplicationRead']
type PortfolioCellRead = components['schemas']['PortfolioCellRead']
type Quadrant = components['schemas']['Quadrant']

/** A radar as `GET /analytics/technology-radar` returns it: one standard, one unclassified. */
export function aRadar(overrides: Partial<RadarRead> = {}): RadarRead {
  return {
    rings: ['emerging', 'standard', 'contained', 'retired'],
    sectors: [{ key: 'type:system_software', kind: 'element_type', name: 'system_software' }],
    blips: [
      {
        element_id: 'bbbbbbbb-0000-4000-8000-000000000001',
        name: 'PostgreSQL',
        element_type: 'system_software',
        status: 'standard',
        ring: 1,
        sector: 'type:system_software',
        level: 1,
      },
    ],
    total: 2,
    unclassified: 1,
    unreadable: [],
    ...overrides,
  }
}

export function aCapabilityNode(overrides: Partial<CapabilityNodeRead> = {}): CapabilityNodeRead {
  return {
    element_id: 'cccccccc-0000-4000-8000-000000000001',
    name: 'Facturer',
    parent_id: null,
    depth: 0,
    current: 2,
    target: 4,
    gap: 2,
    current_level: 2,
    target_level: 3,
    gap_level: 2,
    unreadable: [],
    ...overrides,
  }
}

export function aCapabilityMap(overrides: Partial<CapabilityMapRead> = {}): CapabilityMapRead {
  return {
    nodes: [aCapabilityNode()],
    total: 1,
    assessed: 1,
    targeted: 1,
    regressions: 0,
    unreadable: 0,
    maturity_max: 5,
    ...overrides,
  }
}

export function aPortfolioApplication(
  overrides: Partial<PortfolioApplicationRead> = {},
): PortfolioApplicationRead {
  return {
    element_id: 'dddddddd-0000-4000-8000-000000000001',
    name: 'CRM',
    business_fit: 4,
    technical_fit: 2,
    quadrant: 'migrate',
    decision: null,
    diverges: false,
    unreadable: [],
    ...overrides,
  }
}

function quadrantOf(business: number, technical: number): Quadrant {
  if (business >= 3) return technical >= 3 ? 'invest' : 'migrate'
  return technical >= 3 ? 'tolerate' : 'eliminate'
}

/** A portfolio with its 25 squares, the given applications placed by their scores. */
export function aPortfolio(applications: PortfolioApplicationRead[] = [aPortfolioApplication()]): PortfolioRead {
  const cells: PortfolioCellRead[] = []
  for (let business = 1; business <= 5; business++) {
    for (let technical = 1; technical <= 5; technical++) {
      cells.push({
        business_fit: business,
        technical_fit: technical,
        quadrant: quadrantOf(business, technical),
        application_ids: applications
          .filter((a) => a.business_fit === business && a.technical_fit === technical)
          .map((a) => a.element_id),
      })
    }
  }
  return {
    threshold: 3,
    applications,
    cells,
    quadrants: {
      tolerate: applications.filter((a) => a.quadrant === 'tolerate').length,
      invest: applications.filter((a) => a.quadrant === 'invest').length,
      migrate: applications.filter((a) => a.quadrant === 'migrate').length,
      eliminate: applications.filter((a) => a.quadrant === 'eliminate').length,
    },
    total: applications.length,
    unscored: applications.filter((a) => a.quadrant === null).length,
    unreadable: 0,
    diverging: applications.filter((a) => a.diverges).length,
  }
}
