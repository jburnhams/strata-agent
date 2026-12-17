import { describe, expect, it } from 'vite-plus/test'
import { armLink } from '../../src/screens/ArmsScreen'
import { initialArms } from '../../src/mocks/fixtures'
import { openApp, screen, within } from '../utils/render'

describe('Review configurations', () => {
  it('lists each arm with its failures, errors and retries, and links to the reviews behind it', async () => {
    const { user, router } = openApp('/reviews/arms')

    const glm = await screen.findByRole('link', {
      name: 'glm-5.3-opencode-go-api>free',
    })
    const row = glm.closest('tr')!
    expect(within(row).getByText('glm-5.3')).toBeInTheDocument()
    expect(within(row).getByText('3')).toHaveAttribute('title', 'quota 2, outage 1') // errors, by kind
    expect(within(row).getByText('12.5')).toBeInTheDocument()
    expect(within(row).getByText('25%')).toBeInTheDocument()
    const clean = screen.getByRole('link', { name: 'small' }).closest('tr')!
    expect(within(clean).getAllByText('–').length).toBeGreaterThan(3) // nothing finished: blanks, not zeros
    expect(within(clean).queryByRole('link', { name: '0' })).not.toBeInTheDocument() // no failures: no link

    await user.click(glm)
    expect(router.state.location.pathname).toBe('/reviews')
    expect(router.state.location.search).toContain('model=glm-5.3-opencode-go-api%3Efree')
    expect(await screen.findByRole('link', { name: 'me/app#4' })).toBeInTheDocument() // the arm's reviews
    expect(screen.getByRole('link', { name: 'me/lib#10' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/lib#9' })).not.toBeInTheDocument()
    expect(screen.getByText(/Only reviews asked of/)).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Show all' }))
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Compare review configurations' })).toHaveAttribute('href', '/reviews/arms')
  })

  it('goes from the failed count to the failed reviews, and can split by size', async () => {
    const { user, router } = openApp('/reviews/arms')
    const glm = await screen.findByRole('link', { name: 'glm-5.3-opencode-go-api>free' })
    await user.click(within(glm.closest('tr')!).getByRole('link', { name: '1' })) // the failed count
    expect(router.state.location.search).toContain('status=failed')
    expect(await screen.findByRole('link', { name: 'me/lib#10' })).toBeInTheDocument()

    openApp('/reviews/arms?split=size&since=2026-12-16')
    expect((await screen.findAllByText('100-499')).length).toBe(2)
  })

  it('names the tool options and size of the arm it is filtered to', async () => {
    openApp('/reviews?model=glm-5.3&served_by=glm-5.3&tools=tool_shares%3DHistory%3D100&size=2000%2B')
    expect(await screen.findByText(/, tool_shares=History=100/)).toBeInTheDocument()
    expect(screen.getByText(/, 2000\+/)).toBeInTheDocument()
  })

  it('builds the link to an arm with its tools, size and window', () => {
    const arm = {
      ...initialArms[0],
      tools: 'tool_shares=History=100',
      size: '2000+',
    }
    const link = armLink(arm, '2026-12-16', 'failed')
    expect(link).toContain('tools=tool_shares%3DHistory%3D100')
    expect(link).toContain('size=2000%2B')
    expect(link).toContain('since=2026-12-16')
    expect(link).toContain('status=failed')
  })
})
