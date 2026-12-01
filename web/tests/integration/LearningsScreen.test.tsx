import { describe, expect, it } from 'vite-plus/test'
import { learningsEmpty } from '../../src/mocks/handlers'
import { openApp, screen } from '../utils/render'
import { server } from '../utils/server'

describe('Learnings', () => {
  it('lists candidate learnings and transitions promote / reject / reset', async () => {
    const { user } = openApp('/learnings')

    expect(await screen.findByText(/Hatch fitter fits sharp rectangle borders/i)).toBeInTheDocument()
    expect(screen.getByText('tool:detect_hatching')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#2' })).toHaveAttribute('href', '/runs/2')

    await user.click(screen.getByRole('button', { name: 'Promote learning #2' }))
    expect(await screen.findByRole('button', { name: 'Reset learning #2' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Reject learning #2' }))
    expect(await screen.findByRole('button', { name: 'Promote learning #2' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Reset learning #2' }))
    expect(await screen.findByRole('button', { name: 'Reject learning #2' })).toBeInTheDocument()
  })

  it('shows the empty state when no learnings have been captured', async () => {
    server.use(learningsEmpty)
    openApp('/learnings')

    expect(await screen.findByText('No learnings captured')).toBeInTheDocument()
  })
})
