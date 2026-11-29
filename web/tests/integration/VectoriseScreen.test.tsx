import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { vectorItemsEmpty } from '../../src/mocks/handlers'
import { openApp, screen } from '../utils/render'
import { mock, server } from '../utils/server'

describe('Vectorise workbench', () => {
  it('lists backends and corpus items, seeds when empty, and opens the comparison gallery', async () => {
    mock.vectorItems = []
    const { user } = openApp('/vectorise')

    expect(await screen.findByText('vtracer')).toBeInTheDocument()
    expect(screen.getByText('Corpus is empty')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Seed starter corpus' }))
    expect(await screen.findByRole('link', { name: 'circle_and_arc' })).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'circle_and_arc' }))
    expect(await screen.findByRole('heading', { name: 'Comparison: vtracer:tight' })).toBeInTheDocument()
    expect(screen.getByText('pareto')).toBeInTheDocument()
    expect(screen.getByText('dominated')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Inspect potrace:smooth' }))
    expect(await screen.findByRole('heading', { name: 'Comparison: potrace:smooth' })).toBeInTheDocument()
  })

  it('runs a baseline sweep on an unswept item', async () => {
    const { user } = openApp('/vectorise/2')

    expect(await screen.findByText('No baseline candidates yet')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Run baseline sweep' }))
    expect(await screen.findByRole('heading', { name: 'Comparison: vtracer:tight' })).toBeInTheDocument()
  })

  it('shows empty backends cleanly', async () => {
    server.use(
      vectorItemsEmpty,
      http.get('*/api/vectorise/backends', () => HttpResponse.json([])),
    )
    openApp('/vectorise')
    expect(await screen.findByText('No backends registered')).toBeInTheDocument()
  })
})
