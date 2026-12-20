import { describe, expect, it, vi } from 'vite-plus/test'
import { clustersEmpty } from '../../src/mocks/handlers'
import { openApp, screen } from '../utils/render'
import { server } from '../utils/server'

describe('Issues', () => {
  // The status each PATCH to /api/clusters/:id carried, read from the fetches the screen made.
  const sentStatuses = (calls: unknown[][]): string[] => {
    const out: string[] = []
    for (const [input, init] of calls) {
      const url = input instanceof Request ? input.url : String(input)
      const request = init as RequestInit | undefined
      if (url.includes('/api/clusters/') && request?.method === 'PATCH') {
        out.push((JSON.parse(request.body as string) as { status: string }).status)
      }
    }
    return out
  }

  it('lists the groups with their counts and resolves a whole group at once', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
    const { user } = openApp('/issues')

    expect(await screen.findByText('Specialist runs get a model with no chat role')).toBeInTheDocument()
    expect(screen.getByText(/A preflight check on the assignment would stop it/)).toBeInTheDocument()
    expect(screen.getByText('setup:diagram.specialist model assignment')).toBeInTheDocument()
    expect(screen.getByText('Said in 4 different ways')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Resolve all issue #7' }))
    expect(await screen.findByRole('button', { name: 'Reopen all issue #7' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Reopen all issue #7' }))
    expect(await screen.findByRole('button', { name: 'Resolve all issue #7' })).toBeInTheDocument()
    expect(sentStatuses(spy.mock.calls)).toEqual(['resolved', 'open'])
    spy.mockRestore()
  })

  it('has a Learnings tab whose groups are rejected as a whole, not resolved', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
    const { user } = openApp('/issues')

    await user.click(await screen.findByRole('tab', { name: 'Learnings' }))
    expect(await screen.findByText('Call the checker tools by name')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reject all issue #9' }))
    expect(await screen.findByRole('button', { name: 'Reopen all issue #9' })).toBeInTheDocument()
    expect(sentStatuses(spy.mock.calls)).toEqual(['rejected'])
    spy.mockRestore()
  })

  it('says how to group reports when there are none', async () => {
    server.use(clustersEmpty)
    openApp('/issues')

    expect(await screen.findByText('No issues grouped yet')).toBeInTheDocument()
  })
})
