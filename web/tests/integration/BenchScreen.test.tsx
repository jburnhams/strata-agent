import { describe, expect, it } from 'vite-plus/test'
import { benchRun } from '../../src/mocks/fixtures'
import { benchEmpty, paths } from '../../src/mocks/handlers'
import { openApp, screen, within } from '../utils/render'
import { server } from '../utils/server'
import { HttpResponse, http } from 'msw'

describe('Benchmark', () => {
  it('lists runs and opens one, showing what was found and missed per pull request', async () => {
    const { user, router } = openApp('/bench')

    await user.click(await screen.findByRole('link', { name: 'baseline-001' }))
    expect(await screen.findByRole('heading', { name: 'baseline-001' })).toBeInTheDocument()
    const raised = screen.getByRole('grid', { name: 'What the reviewer raised' })
    expect(within(raised).getByText('known issue')).toBeInTheDocument()
    expect(within(raised).getByText('false alarm')).toBeInTheDocument()
    expect(within(screen.getByRole('grid', { name: 'Known issues in this pull request' })).getByText('missed')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'example_shop_9-12345678' }))
    expect(router.state.location.search).toContain('pr=example_shop_9-12345678')
    expect(screen.getAllByText('The discount is applied twice.')).toHaveLength(2)
  })

  it('says so when a run has no findings and no golden set', async () => {
    server.use(
      http.get(`*${paths.benchRun}`, () =>
        HttpResponse.json({
          ...benchRun,
          run: { ...benchRun.run, reviewer_model: '' },
          prs: [{ ...benchRun.prs[0], findings: [], golden: [] }],
        }),
      ),
    )
    openApp('/bench/1')

    expect(await screen.findByText('No findings')).toBeInTheDocument()
    expect(screen.getByText(/Known issues were not imported/)).toBeInTheDocument()
    expect(screen.getByText(/strata-agent reviewed/)).toBeInTheDocument()
  })

  it('names the agent, or nothing, when a run does not say its reviewer model', async () => {
    const bare = { ...benchRun.run, reviewer_model: '', reviewer_cost_usd: null }
    server.use(http.get(`*${paths.benchRuns}`, () => HttpResponse.json([bare, { ...bare, id: 2, name: 'bare', agent: '' }])))
    openApp('/bench?sort=cost')

    expect(await screen.findByText('strata-agent', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'bare' })).toHaveAttribute('href', '/bench/2')
  })

  it('shows the empty state before anything is imported', async () => {
    server.use(benchEmpty)
    openApp('/bench')

    expect(await screen.findByText('No benchmark runs')).toBeInTheDocument()
  })
})
