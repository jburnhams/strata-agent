import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { openApp, screen, within } from '../utils/render'
import { roundReviewDoc, roundReviewRow } from '../../src/mocks/fixtures'
import { server } from '../utils/server'

describe('Round reviews', () => {
  it('lists the reviewed kinds with their findings and links to the review and the run', async () => {
    openApp('/round-reviews')
    expect(await screen.findByRole('link', { name: /Sounds/ })).toHaveAttribute('href', '/round-reviews/21')
    expect(screen.getByText('1 major')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#21' })).toHaveAttribute('href', '/runs/21')
  })

  it('says how to make one when there are none', async () => {
    server.use(http.get('*/api/round-reviews', () => HttpResponse.json([])))
    openApp('/round-reviews')
    expect(await screen.findByText('No round reviews yet')).toBeInTheDocument()
  })

  it('shows every board and plays every clip of a review, with what the speech model heard', async () => {
    openApp('/round-reviews/21')
    expect(await screen.findByRole('heading', { name: 'The target is said as another word' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'sounds-L0-s11' })).toHaveAttribute('href', '#sounds-L0-s11')
    const round = within(screen.getByRole('region', { name: 'sounds-L0-s11' }))
    expect(round.getByRole('img', { name: 'Board of sounds-L0-s11' })).toHaveAttribute(
      'src',
      expect.stringContaining(`/api/artifacts/${'d'.repeat(64)}/raw`),
    )
    expect(round.getByLabelText('Clip of “/t/”')).toHaveAttribute('src', expect.stringContaining(`/api/artifacts/${'e'.repeat(64)}/raw`))
    expect(round.getByText(/Speech model heard/)).toBeInTheDocument()
    expect(round.getByText(/blind solver agrees/)).toBeInTheDocument()
    const second = within(screen.getByRole('region', { name: 'sounds-L1-s11' }))
    expect(second.getByText('No screenshot')).toBeInTheDocument()
    expect(second.getByText(/browser's own voice/)).toBeInTheDocument()
  })

  it('plays the audio an agent heard in a run transcript', async () => {
    server.use(
      http.get('*/api/runs/:id/events', () =>
        HttpResponse.json([
          {
            id: 1,
            run_id: 2,
            seq: 1,
            kind: 'tool_result',
            payload: { name: 'Listen', is_error: false, audio_refs: ['f'.repeat(64)] },
            created: '2026-12-16T01:00:00Z',
          },
        ]),
      ),
    )
    openApp('/runs/2')
    const player = await screen.findByLabelText(`Audio ${'f'.repeat(8)}`)
    expect(player).toHaveAttribute('src', expect.stringContaining(`/api/artifacts/${'f'.repeat(64)}/raw`))
  })

  it('reads a clean kind, a blocker, and a solver that disagrees or is unsure', async () => {
    server.use(
      http.get('*/api/round-reviews', () =>
        HttpResponse.json([
          { ...roundReviewRow, run_id: 30, findings: 0, major: 0, minor: 0 },
          { ...roundReviewRow, run_id: 31, findings: 1, blocker: 1, major: 0, minor: 0 },
        ]),
      ),
    )
    openApp('/round-reviews')
    expect(await screen.findByText('none')).toBeInTheDocument()
    expect(screen.getByText('1 blocker')).toBeInTheDocument()
    server.use(
      http.get('*/api/round-reviews/21', () =>
        HttpResponse.json({
          ...roundReviewDoc,
          finding_list: [],
          round_list: [
            { ...roundReviewDoc.round_list[0], tried_right: null, solver: { agrees_with_key: false, sure: false } },
            { ...roundReviewDoc.round_list[0], id: 'sounds-L2-s11', tried_right: true, solver: { agrees_with_key: true } },
          ],
        }),
      ),
    )
    openApp('/round-reviews/21')
    expect(await screen.findByText('No findings')).toBeInTheDocument()
    expect(screen.getByText('blind solver disagrees, unsure')).toBeInTheDocument()
    expect(screen.getByText('blind solver agrees')).toBeInTheDocument()
  })
})
