// Translation tables for the ADM engagements (docs/adr/0083), and not one rule:
// which phase offers what, and what a completion waits for, is the API's
// (`actions`, `missing`). The `Record`s are exhaustive over the generated
// types, so a phase or a deliverable the backend adds stops the build here.
import type { components } from '../../api/schema'

export type Phase = components['schemas']['Phase']
export type PhaseState = components['schemas']['PhaseState']
export type PhaseAction = components['schemas']['PhaseAction']
export type EngagementStatus = components['schemas']['EngagementStatus']
export type EngagementAction = components['schemas']['EngagementAction']
export type DeliverableKind = components['schemas']['DeliverableKind']
export type DeliverableState = components['schemas']['DeliverableState']

export const PHASE_LABELS: Record<Phase, string> = {
  preliminary: 'Phase préliminaire',
  a: 'Phase A — Vision d’architecture',
  b: 'Phase B — Architecture métier',
  c: 'Phase C — Systèmes d’information',
  d: 'Phase D — Architecture technologique',
  e: 'Phase E — Opportunités et solutions',
  f: 'Phase F — Planification de la migration',
  g: 'Phase G — Gouvernance de la mise en œuvre',
  h: 'Phase H — Gestion du changement',
  requirements_management: 'Gestion des exigences',
}

/** The short name a list shows: « Phase A », « Préliminaire ». */
export const PHASE_SHORT: Record<Phase, string> = {
  preliminary: 'Préliminaire',
  a: 'Phase A',
  b: 'Phase B',
  c: 'Phase C',
  d: 'Phase D',
  e: 'Phase E',
  f: 'Phase F',
  g: 'Phase G',
  h: 'Phase H',
  requirements_management: 'Exigences',
}

export const PHASE_STATE_LABELS: Record<PhaseState, string> = {
  not_started: 'Pas commencée',
  in_progress: 'En cours',
  completed: 'Terminée',
  skipped: 'Passée',
}

export const PHASE_ACTION_LABELS: Record<PhaseAction, string> = {
  start: 'Démarrer',
  complete: 'Terminer',
  skip: 'Passer',
}

export const STATUS_LABELS: Record<EngagementStatus, string> = {
  draft: 'Brouillon',
  active: 'Actif',
  closed: 'Clos',
  cancelled: 'Annulé',
}

export const ENGAGEMENT_ACTION_LABELS: Record<EngagementAction, string> = {
  activate: 'Activer',
  close: 'Clore',
  reopen: 'Rouvrir',
  cancel: 'Annuler l’engagement',
}

export const DELIVERABLE_LABELS: Record<DeliverableKind, string> = {
  architecture_vision: 'Vision d’architecture',
  statement_of_architecture_work: 'Énoncé de travail d’architecture',
  architecture_definition_document: 'Document de définition de l’architecture',
  architecture_requirements_specification: 'Spécification des exigences d’architecture',
  architecture_roadmap: 'Feuille de route d’architecture',
  implementation_migration_plan: 'Plan de mise en œuvre et de migration',
  architecture_contract: 'Contrat d’architecture',
  compliance_assessment: 'Évaluation de conformité',
  change_request: 'Demande de changement',
}

export const DELIVERABLE_STATE_LABELS: Record<DeliverableState, string> = {
  expected: 'Attendu',
  draft: 'Brouillon',
  in_review: 'En revue',
  accepted: 'Accepté',
  waived: 'Dispensé',
}

/**
 * Where the register that feeds a deliverable is read (docs/adr/0086, 0087): a
 * link, not a rule — the state shown beside it is the API's.
 */
export const REGISTER_TABS: Partial<Record<DeliverableKind, string>> = {
  compliance_assessment: 'revues',
  change_request: 'demandes',
}
