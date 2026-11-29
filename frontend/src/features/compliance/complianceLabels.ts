// Translation tables for compliance governance (docs/adr/0086, 0087), and not
// one rule: which gesture is offered, what a review's outcome is, whether a
// dispensation has expired — the API decides and says so. The `Record`s are
// exhaustive over the generated types, so a value the backend adds stops the
// build instead of showing a raw code.
import type { components } from '../../api/schema'

type Schemas = components['schemas']
export type ComplianceLevel = Schemas['ComplianceLevel']
export type ReviewState = Schemas['ReviewState']
export type ReviewAction = Schemas['ReviewAction']
export type ReviewOutcome = Schemas['ReviewOutcome']
export type DispensationState = Schemas['DispensationState']
export type DispensationDecision = Schemas['DispensationDecision']
export type ChangeRequestState = Schemas['ChangeRequestState']
export type ChangeRequestAction = Schemas['ChangeRequestAction']
export type ChangeClass = Schemas['ChangeClass']
export type Consequence = Schemas['Consequence']
export type ApprovalState = Schemas['ApprovalState']

export const LEVEL_LABELS: Record<ComplianceLevel, string> = {
  irrelevant: 'Sans objet',
  consistent: 'Cohérent',
  compliant: 'Conforme (partiel)',
  conformant: 'Conformant',
  fully_conformant: 'Pleinement conformant',
  non_conformant: 'Non conforme',
}

export const REVIEW_STATE_LABELS: Record<ReviewState, string> = {
  draft: 'Brouillon',
  submitted: 'Soumise',
  approved: 'Approuvée',
  rejected: 'Rejetée',
}

export const REVIEW_ACTION_LABELS: Record<ReviewAction, string> = {
  submit: 'Soumettre',
  reopen: 'Rouvrir',
  approve: 'Approuver',
  reject: 'Rejeter',
}

export const OUTCOME_LABELS: Record<ReviewOutcome, string> = {
  not_assessed: 'Non évaluée',
  conformant: 'Conforme',
  conformant_with_dispensations: 'Conforme avec dérogations',
  non_conformant: 'Non conforme',
}

export const DISPENSATION_STATE_LABELS: Record<DispensationState, string> = {
  requested: 'Demandée',
  granted: 'Accordée',
  refused: 'Refusée',
  revoked: 'Révoquée',
  superseded: 'Remplacée',
}

export const DECISION_LABELS: Record<DispensationDecision, string> = {
  grant: 'Accorder',
  refuse: 'Refuser',
  revoke: 'Révoquer',
}

export const CHANGE_STATE_LABELS: Record<ChangeRequestState, string> = {
  submitted: 'Soumise',
  assessed: 'Évaluée',
  approved: 'Approuvée',
  rejected: 'Rejetée',
  closed: 'Close',
}

export const CHANGE_ACTION_LABELS: Record<ChangeRequestAction, string> = {
  assess: 'Évaluer',
  approve: 'Approuver',
  reject: 'Rejeter',
  close: 'Clore',
}

export const CHANGE_CLASS_LABELS: Record<ChangeClass, string> = {
  simplification: 'Simplification',
  incremental: 'Incrémental',
  rearchitecting: 'Ré-architecture',
}

export const CONSEQUENCE_LABELS: Record<Consequence, string> = {
  change_management: 'Gestion du changement, sans nouveau cycle',
  partial_cycle: 'Cycle ADM partiel',
  new_cycle: 'Nouveau cycle ADM',
}

export const APPROVAL_LABELS: Record<ApprovalState, string> = {
  draft: 'Brouillon',
  in_review: 'En revue',
  approved: 'Approuvé',
}

export const TABS = {
  revues: 'Revues',
  derogations: 'Dérogations',
  contrats: 'Contrats',
  demandes: 'Demandes de changement',
} as const

export type Tab = keyof typeof TABS

export function isTab(value: unknown): value is Tab {
  return typeof value === 'string' && Object.hasOwn(TABS, value)
}
