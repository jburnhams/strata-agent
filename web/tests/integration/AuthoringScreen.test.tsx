import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { openApp, screen, within } from '../utils/render'
import { authoringRunDoc } from '../../src/mocks/fixtures'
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

  it('marks the chosen version and what adoption did, counts code problems and copes with a run that has no agent run, sources or readings', async () => {
    server.use(
      http.get('*/api/authoring/3', () =>
        HttpResponse.json({
          ...authoringRunDoc,
          run_id: null,
          passed_version: null,
          source_names: [],
          proposed_version: null,
          chosen_version: 2,
          adoption: 'Adopted by hand in flashtap #300.',
          candidate_list: [
            { ...authoringRunDoc.candidate_list[0], code_problems: 1, readings: [] },
            {
              ...authoringRunDoc.candidate_list[1],
              code_problems: 2,
              readings: [{ reader: 'sanity', ok: true, model: null, summary: '', problems: ['same note', 'same note'] }],
            },
          ],
        }),
      ),
    )
    openApp('/authoring/3')
    expect(await screen.findByText('Adoption: Adopted by hand in flashtap #300.')).toBeInTheDocument()
    expect(screen.getByText('none')).toBeInTheDocument()
    expect(screen.queryByText(/Checked against/)).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Run transcript' })).not.toBeInTheDocument()
    const first = within(screen.getByRole('region', { name: 'Version 1' }))
    expect(first.getByText('1 code problem')).toBeInTheDocument()
    expect(first.getByText('No reader read this version.')).toBeInTheDocument()
    const second = within(screen.getByRole('region', { name: 'Version 2' }))
    expect(second.getByText('chosen')).toBeInTheDocument()
    expect(second.getByText('2 code problems')).toBeInTheDocument()
    expect(second.getAllByText('same note')).toHaveLength(2)
  })
})
