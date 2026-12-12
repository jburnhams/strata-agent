import { describe, expect, it } from 'vite-plus/test'
import { mock } from '../../src/mocks/handlers'
import { describeCost } from '../../src/screens/ReviewsScreen'
import { openApp, screen, waitFor, within } from '../utils/render'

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
    expect(screen.getAllByRole('link', { name: 'Transcript' })[0]).toHaveAttribute('href', '/runs/11')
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

    await user.selectOptions(screen.getByLabelText('Order'), 'desc')
    expect(await screen.findAllByRole('link', { name: /^me\/\w+#\d+$/ })).toHaveLength(6)
    expect(numbers()).toEqual([10, 9, 5, 4, 3, 2])
  })

  it('searches the repository, the reason or the commit', async () => {
    const { user } = openApp('/reviews')
    await screen.findByRole('link', { name: 'me/app#4' })

    await user.type(screen.getByRole('searchbox', { name: /Search/ }), 'bot{Enter}') // Enter submits the form: nothing is sent, the filter follows the typing
    await waitFor(() => expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()) // the URL follows the typing a moment later
    expect(await screen.findByText('authored by a bot')).toBeInTheDocument()
  })

  it('shows one PR when linked to by number, and ignores a sort it does not know', async () => {
    openApp('/reviews?number=9&order=desc&sort=bogus')
    expect(await screen.findByRole('link', { name: 'me/lib#9' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'me/app#4' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Sort by')).toHaveValue('updated') // the unknown sort reads as the default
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
    expect(describeCost({ cost_usd: 0, list_cost_usd: 0 })).toBe('no cost reported')
    expect(describeCost({ cost_usd: 0.05, list_cost_usd: 0.05 })).toBe('$0.0500')
    expect(describeCost({ cost_usd: 0, list_cost_usd: 0.0213 })).toBe('$0.0000 charged, $0.0213 at list price')
  })
})
