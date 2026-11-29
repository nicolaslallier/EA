import { render, screen } from '@testing-library/vue'
import { describe, expect, it } from 'vitest'

import ViewpointPanel from '../src/features/metamodel/ViewpointPanel.vue'
import { VIEWPOINTS } from './support/api'

describe('ViewpointPanel', () => {
  it('shows stakeholders, concerns and permitted types of the chosen viewpoint', () => {
    render(ViewpointPanel, {
      props: { viewpoint: VIEWPOINTS[0], typeLabel: (value: string) => `<${value}>` },
    })

    expect(screen.getByRole('heading', { name: /Organisation/ })).toBeInTheDocument()
    expect(screen.getByText('enterprise architects, managers')).toBeInTheDocument()
    expect(screen.getByText(/identification of competencies/)).toBeInTheDocument()
    expect(screen.getByText('<business_actor>')).toBeInTheDocument()
    expect(screen.getByText('<junction>')).toBeInTheDocument()
    expect(screen.getByText(/admis \(5\)/)).toBeInTheDocument()
  })
})
