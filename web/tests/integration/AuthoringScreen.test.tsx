import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { openApp, screen, within } from '../utils/render'
import { server } from '../utils/server'

describe('Authoring', () => {
  it('lists the runs with their result and links to the run and its transcript', async () => {
    openApp('/authoring')
    expect(await screen.findByRole('link', { name: /#3/ })).toHaveAttribute('href', '/authoring/3')
    expect(screen.getByText('version 2 passed')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#40' })).toHaveAttribute('href', '/runs/40')
  })

  it('says how to start one when there are none', async () => {
    server.use(http.get('*/api/authoring', () => HttpResponse.json([])))
    openApp('/authoring')
    expect(await screen.findByText('No authoring runs yet')).toBeInTheDocument()
  })

  it('shows each version with what each reader said and what changed', async () => {
    openApp('/authoring/3')
    expect(await screen.findByText('Checked against: kind-dossier, word-table')).toBeInTheDocument()
    const first = within(screen.getByRole('region', { name: 'Version 1' }))
    expect(first.getByText('review did not pass')).toBeInTheDocument()
    expect(first.getByText('major (aids): picture above the tiles')).toBeInTheDocument()
    const second = within(screen.getByRole('region', { name: 'Version 2' }))
    expect(second.getByText('passed every check')).toBeInTheDocument()
    expect(second.getByText('proposed')).toBeInTheDocument()
    expect(second.getByText(/\+show = ""/)).toBeInTheDocument()
    expect(second.getByText('“scissors” is plural')).toBeInTheDocument()
  })

  it('says so when the run does not exist or no version passed', async () => {
    openApp('/authoring/999')
    expect(await screen.findByText(/does not exist/)).toBeInTheDocument()
  })

  it('lists a run no version passed as such', async () => {
    server.use(
      http.get('*/api/authoring', () =>
        HttpResponse.json([
          {
            id: 4,
            kind: 'round_spec',
            status: 'failed',
            judgement_mode: 'gate',
            run_id: null,
            candidates: 1,
            passed_version: null,
            models: {},
            created: '2026-12-18T12:00:00Z',
          },
        ]),
      ),
    )
    openApp('/authoring')
    expect(await screen.findByText('no version passed')).toBeInTheDocument()
  })
})
