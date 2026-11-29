// The ArchiMate viewpoints of Appendix C, fetched from the backend.
//
// Which element types a viewpoint shows is the API's to say: `/metamodel/viewpoints`
// answers from the same library the API refuses a box with (docs/adr/0081). The
// tables below are translations only — the French name of a viewpoint and of its
// category — and restate no rule (docs/adr/0012).
import { computed, ref } from 'vue'

import type { components } from '../../api/schema'
import { api, messageOf, unwrap } from '../../lib/api'

export type ViewpointRead = components['schemas']['ViewpointRead']
export type ViewpointId = components['schemas']['ViewpointId']
export type ViewpointCategory = components['schemas']['ViewpointCategory']

/** The French name of each viewpoint; the API serves the standard's English one. */
export const VIEWPOINT_LABELS: Record<ViewpointId, string> = {
  organization: 'Organisation',
  application_structure: 'Structure applicative',
  information_structure: "Structure de l'information",
  technology: 'Technologie',
  layered: 'En couches',
  physical: 'Physique',
  product: 'Produit',
  application_usage: 'Usage applicatif',
  technology_usage: 'Usage technologique',
  business_process_cooperation: 'Coopération des processus métier',
  application_cooperation: 'Coopération applicative',
  service_realization: 'Réalisation de service',
  implementation_deployment: 'Implémentation et déploiement',
  stakeholder: 'Parties prenantes',
  goal_realization: 'Réalisation des buts',
  requirements_realization: 'Réalisation des exigences',
  motivation: 'Motivation',
  strategy: 'Stratégie',
  capability: 'Carte des capacités',
  value_stream: 'Chaîne de valeur',
  outcome_realization: 'Réalisation des résultats',
  resource: 'Carte des ressources',
  project: 'Projet',
  migration: 'Migration',
  implementation_migration: 'Implémentation et migration',
}

/** How Appendix C groups them. */
export const VIEWPOINT_CATEGORY_LABELS: Record<ViewpointCategory, string> = {
  composition: 'Composition',
  support: 'Support',
  cooperation: 'Coopération',
  realization: 'Réalisation',
  motivation: 'Motivation',
  strategy: 'Stratégie',
  implementation_migration: 'Implémentation et migration',
}

export type ViewpointGroup = { category: ViewpointCategory; viewpoints: ViewpointRead[] }

/** The library grouped by category, in the order the API serves it. */
export function groupByCategory(viewpoints: ViewpointRead[]): ViewpointGroup[] {
  const groups = new Map<ViewpointCategory, ViewpointRead[]>()
  for (const viewpoint of viewpoints) {
    groups.set(viewpoint.category, [...(groups.get(viewpoint.category) ?? []), viewpoint])
  }
  return [...groups].map(([category, members]) => ({ category, viewpoints: members }))
}

export function useViewpoints() {
  const viewpoints = ref<ViewpointRead[]>([])
  const error = ref('')
  let loaded: Promise<void> | null = null

  const byCategory = computed(() => groupByCategory(viewpoints.value))

  function find(id: string | null | undefined): ViewpointRead | undefined {
    return id ? viewpoints.value.find((viewpoint) => viewpoint.id === id) : undefined
  }

  /** Fetched once per instance: the library is reference data and does not move. */
  function load(): Promise<void> {
    loaded ??= (async () => {
      error.value = ''
      try {
        viewpoints.value = unwrap(await api.GET('/metamodel/viewpoints', {}))
      } catch (caught) {
        error.value = messageOf(caught)
        loaded = null
      }
    })()
    return loaded
  }

  return { viewpoints, byCategory, error, find, load }
}
