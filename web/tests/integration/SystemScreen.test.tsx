import { createQueryClient } from 'strata-react'
import { describe, expect, it } from 'vite-plus/test'
import { keys } from '../../src/api'
import { systemStatus } from '../../src/mocks/fixtures'
import { noStrandedRuns, strandedError, strandedRuns, systemError, systemNearlyFull, systemUnread } from '../../src/mocks/handlers'
import { openApp, screen } from '../utils/render'
import { server } from '../utils/server'

describe('System', () => {
  it('answers with the data disk and shows Keel Core counts', async () => {
    openApp('/system')
    expect(await screen.findByText(/^Everything is running\. The data disk is 59% full/)).toBeInTheDocument()
    const meter = screen.getByRole('meter', { name: 'Data disk space used' })
    expect(meter).toHaveAttribute('aria-valuenow', String(512e9 - 210.4e9))
    expect(screen.getByText('Answering')).toBeInTheDocument()
    expect(screen.getByText('/home/ada/.strata-agent')).toBeInTheDocument()
    expect(screen.getByText('772dc27abcde')).toBeInTheDocument()
  })

  it('names the threshold a nearly full disk has crossed', async () => {
    server.use(systemNearlyFull)
    openApp('/system')
    expect(await screen.findByText(/Free space before runs stop saving/)).toBeInTheDocument()
    expect(screen.getByText('Nearly full')).toBeInTheDocument()
  })

  it('handles unread disk and installed package', async () => {
    server.use(systemUnread)
    openApp('/system')
    expect(await screen.findByText('Everything is running. The data disk could not be read.')).toBeInTheDocument()
    expect(screen.getByText('Installed package')).toBeInTheDocument()
  })

  it('shows stale readings when a later poll fails', async () => {
    const client = createQueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(keys.system, systemStatus, { updatedAt: Date.UTC(2026, 10, 9, 8, 50) })
    server.use(systemError)
    openApp('/system', { client })
    expect(await screen.findByText(/These readings are from (\w+ )?08:50\./)).toBeInTheDocument()
    expect(screen.getByText('Not answering')).toBeInTheDocument()
  })

  it('reports when the server cannot answer', async () => {
    server.use(systemError)
    openApp('/system')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })

  it('lists the runs that should be moving and are not', async () => {
    openApp('/system')
    expect(await screen.findByText('Waiting for a plan to have allowance')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Run 4' })).toHaveAttribute('href', '/runs/4')
  })

  it('says so when no run is stranded', async () => {
    server.use(noStrandedRuns)
    openApp('/system')
    expect(await screen.findByText('No run is stranded')).toBeInTheDocument()
  })

  it('says how old the list is when a later read fails', async () => {
    const client = createQueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(keys.strandedRuns, strandedRuns, { updatedAt: Date.UTC(2026, 10, 9, 8, 50) })
    server.use(strandedError)
    openApp('/system', { client })
    expect(await screen.findByText(/This list is from (\w+ )?08:50\./)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Run 4' })).toBeInTheDocument()
  })
})
