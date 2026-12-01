import { describe, expect, it } from 'vite-plus/test'
import { problemsEmpty } from '../../src/mocks/handlers'
import { openApp, screen } from '../utils/render'
import { server } from '../utils/server'

describe('Problems', () => {
  it('lists reported problems and toggles resolve / reopen', async () => {
    const { user } = openApp('/problems')

    expect(await screen.findByText(/Touching strokes are merged/i)).toBeInTheDocument()
    expect(screen.getByText('capability:stroke_splitting')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#2' })).toHaveAttribute('href', '/runs/2')

    await user.click(screen.getByRole('button', { name: 'Resolve problem #2' }))
    expect(await screen.findByRole('button', { name: 'Reopen problem #2' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Reopen problem #2' }))
    expect(await screen.findByRole('button', { name: 'Resolve problem #2' })).toBeInTheDocument()
  })

  it('shows the empty state when no problems have been reported', async () => {
    server.use(problemsEmpty)
    openApp('/problems')

    expect(await screen.findByText('No problems reported')).toBeInTheDocument()
  })
})
