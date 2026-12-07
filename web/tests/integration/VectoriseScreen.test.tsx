import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { vectorGateFixture, vectorItemsEmpty } from '../../src/mocks/handlers'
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

  it('runs a Haiku arm and links to its run', async () => {
    const { user } = openApp('/vectorise/1')

    expect(await screen.findByRole('heading', { name: 'Comparison: vtracer:tight' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Haiku steers harness' }))
    expect(await screen.findByRole('heading', { name: 'Comparison: arm_g_haiku_harness:clean' })).toBeInTheDocument()
    expect(screen.getByText(/arm_g_haiku_harness: run #\d+ done/)).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Approve SVG' }))
    expect(await screen.findByRole('status', { name: 'Candidate review' })).toHaveTextContent('Approved')
    await user.click(screen.getByRole('button', { name: 'Haiku draws SVG' }))
    expect(await screen.findByText(/arm_c_haiku_direct: run #\d+ done/)).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Reject SVG' }))
    expect(await screen.findByRole('status', { name: 'Candidate review' })).toHaveTextContent('Rejected')
    await user.click(screen.getByRole('link', { name: 'See each step' }))
    expect(await screen.findByRole('heading', { level: 1, name: /Run #\d+/ })).toBeInTheDocument()
  })

  it.each([
    ['expired', 'Review expired'],
    ['superseded', 'Review superseded'],
  ] as const)('shows a %s review without reply controls', async (state, label) => {
    mock.vectorGates[1] = [vectorGateFixture(state)]
    openApp('/vectorise/1')
    expect(await screen.findByText(label)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve SVG' })).not.toBeInTheDocument()
  })

  it('says when a Haiku run recorded no candidate', async () => {
    server.use(
      http.post('*/api/vectorise/items/:id/agent', () =>
        HttpResponse.json({
          arm: 'arm_g_haiku_harness',
          item_id: 1,
          run: { ...mock.runs[0], id: 77, status: 'blocked', cost_usd: 0.0021 },
          candidate: null,
        }),
      ),
    )
    const { user } = openApp('/vectorise/1')
    await user.click(await screen.findByRole('button', { name: 'Haiku steers harness' }))
    expect(await screen.findByText(/run #77 blocked, no candidate recorded/)).toBeInTheDocument()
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
