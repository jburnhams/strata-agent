import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { describeCost, numberParam } from '../../src/screens/ReviewsScreen'
import { openApp, screen, waitFor, within } from '../utils/render'
import { mock, server } from '../utils/server'

const rows = () => screen.getAllByRole('link', { name: /^me\/\w+#\d+$/ }).map(a => a.textContent ?? '')

describe('Reviews', () => {
  it('lists every review the poller made, newest first, with what became of each', async () => {
    openApp('/reviews')

    expect(await screen.findByRole('link', { name: 'me/app#4' })).toHaveAttribute('href', 'https://github.com/me/app/pull/4')
    expect(screen.getByRole('link', { name: 'me/app#4' })).toBeInTheDocument()
    expect(screen.getByText('a draft')).toBeInTheDocument()
    expect(screen.getByText(/0\s+comments posted\s+of\s+2\s+findings/)).toBeInTheDocument() // held back: no review to link to
    expect(screen.getByText('authored by a bot')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^2\s+comments posted$/ })).toHaveAttribute(
      'href',
      expect.stringContaining('#pullrequestreview-904'),
    )
    expect(screen.getAllByRole('link', { name: 'Transcript' })[0]).toHaveAttribute('href', '/runs/1')
    expect(screen.getByText(/\$0\.0000 charged, \$0\.0498 at list price/)).toBeInTheDocument()
    expect(rows()[0]).toContain('me/app#4') // newest first
    expect(rows().at(-1)).toContain('me/tools#3')
  })

  it('filters by status and by repository, held in the URL', async () => {
    const { user, router } = openApp('/reviews')
    await screen.findByRole('link', { name: 'me/app#4' })

    await user.selectOptions(screen.getByLabelText('Status'), 'skipped')
    expect(router.state.location.search).toBe('?status=skipped')
    expect(await screen.findByText('a draft')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Status'), '')
    await user.selectOptions(screen.getByLabelText('Repository'), 'me/lib')
    expect(router.state.location.search).toBe('?repo=me%2Flib')
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()
  })

  it('sorts by the column asked for, either way', async () => {
    const { user } = openApp('/reviews?sort=number&order=asc')
    await screen.findByRole('link', { name: 'me/tools#2' })
    const numbers = () => screen.getAllByRole('link', { name: /^me\/\w+#\d+$/ }).map(a => Number(/#(\d+)$/.exec(a.textContent ?? '')?.[1]))
    expect(numbers()).toEqual([2, 3, 4, 5, 9, 10])

    await user.click(screen.getByRole('button', { name: /More filters/ }))
    await user.selectOptions(screen.getByLabelText('Order'), '')
    await user.keyboard('{Escape}') // the panel is modal: the list is hidden from the page while it is open
    await waitFor(() => expect(numbers()).toEqual([10, 9, 5, 4, 3, 2]))
  })

  it('searches the repository, the reason or the commit', async () => {
    const { user } = openApp('/reviews')
    await screen.findByRole('link', { name: 'me/app#4' })

    await user.type(screen.getByRole('searchbox', { name: /Search/ }), 'bot{Enter}') // Enter commits at once
    await waitFor(() => expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument())
    expect(await screen.findByText('authored by a bot')).toBeInTheDocument()

    await user.clear(screen.getByRole('searchbox', { name: /Search/ }))
    await user.type(screen.getByRole('searchbox', { name: /Search/ }), 'ME/LIB{Enter}') // a repository, whatever the case
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()

    await user.clear(screen.getByRole('searchbox', { name: /Search/ }))
    await user.type(screen.getByRole('searchbox', { name: /Search/ }), `${mock.reviews[0].head_sha.slice(0, 8)}{Enter}`) // or the start of a commit
    expect(await screen.findAllByRole('link', { name: /^me\/\w+#\d+$/ })).not.toHaveLength(0)
  })

  it('says so when the summary does not load, and the list still does', async () => {
    server.use(http.get('*/api/reviews/summary', () => HttpResponse.json({ detail: 'down' }, { status: 500 })))
    openApp('/reviews')
    expect(await screen.findByRole('link', { name: 'me/app#4' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Try again' }, { timeout: 5000 })).toBeInTheDocument()
  })

  it('asks for a failed review to be run again, once', async () => {
    const { user } = openApp('/reviews')
    await screen.findByRole('link', { name: 'me/lib#10' })
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText(/requested: retry asked for on the Reviews page/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument() // asked once: the poller has it
    expect(mock.reviews.find(r => r.number === 10)?.detail).toMatch(/^requested:/)
  })

  it('reads a PR number that is not a number as no filter', async () => {
    openApp('/reviews?number=abc')
    expect(await screen.findByRole('link', { name: 'me/app#4' })).toBeInTheDocument()
    expect(numberParam('abc')).toBeNull()
    expect(numberParam('12')).toBe(12)
  })

  it('shows one PR when linked to by number, and ignores a sort it does not know', async () => {
    const { user } = openApp('/reviews?number=9&order=desc&sort=bogus')
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /More filters/ }))
    expect(screen.getByLabelText('Sort by')).toHaveValue('') // the unknown sort reads as the default
  })

  it('goes back to the whole list when the search box is emptied', async () => {
    const { user } = openApp('/reviews?q=draft')
    expect(await screen.findByRole('link', { name: 'me/app#5' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/lib#9' })).not.toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox', { name: /Search/ }))
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
  })

  it('shows the counts and says so when nothing matches', async () => {
    openApp('/reviews?repo=me%2Fnothing')
    expect(await screen.findByText('No review matches')).toBeInTheDocument()
    expect(within(screen.getByLabelText('Review summary')).getByText('Heads')).toBeInTheDocument()
  })

  it('pages: the next page comes when asked for, and the end is said', async () => {
    mock.reviews = Array.from({ length: 45 }, (_, i) => ({
      ...mock.reviews[0],
      id: 100 + i,
      number: 100 + i,
      updated: new Date(Date.UTC(2026, 11, 12, 13, i)).toISOString(),
    }))
    const { user } = openApp('/reviews?sort=number&order=asc')
    expect(await screen.findByRole('link', { name: 'me/app#100' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#140' })).not.toBeInTheDocument() // the first page holds 40
    await user.click(await screen.findByRole('button', { name: 'Show more reviews' }))
    expect(await screen.findByRole('link', { name: 'me/app#144' })).toBeInTheDocument()
    expect(await screen.findByText('That is every review.')).toBeInTheDocument()
  })
})

describe('describeCost', () => {
  it('says what was charged and what it is at list price only when they differ', () => {
    expect(describeCost({ cost_usd: 0, list_cost_usd: 0, effective_cost_usd: null })).toBe('no cost reported')
    expect(describeCost({ cost_usd: 0.05, list_cost_usd: 0.05, effective_cost_usd: null })).toBe('$0.0500')
    expect(describeCost({ cost_usd: 0, list_cost_usd: 0.0213, effective_cost_usd: null })).toBe('$0.0000 charged, $0.0213 at list price')
    expect(describeCost({ cost_usd: 0, list_cost_usd: 0.8, effective_cost_usd: 0.01 })).toBe(
      '$0.0000 charged, $0.8000 at list price, about $0.0100 paid',
    )
  })
})
