import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { openApp, screen, within } from '../utils/render'
import { authoringRunDoc, authoringRunRow } from '../../src/mocks/fixtures'
import { mock, server } from '../utils/server'

describe('Authoring', () => {
  it('lists the runs with their result and links to the run and its transcript', async () => {
    openApp('/authoring')
    expect(await screen.findByRole('link', { name: /#3/ })).toHaveAttribute('href', '/authoring/3')
    expect(screen.getByText('version 2 passed')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#40' })).toHaveAttribute('href', '/runs/40')
  })

  it('says why a run ended without a result, whose word it is, and counts the reasons', async () => {
    server.use(
      http.get('*/api/authoring', () =>
        HttpResponse.json([
          { ...authoringRunRow, id: 1, status: 'blocked', ending_reason: 'wanted', ending_reason_by: 'harness' },
          { ...authoringRunRow, id: 2, status: 'failed', ending_reason: 'wanted', ending_reason_by: 'author' },
          { ...authoringRunRow, id: 4, status: 'failed', ending_reason: 'limit', ending_reason_by: 'backfill' },
        ]),
      ),
    )
    openApp('/authoring')
    expect(await screen.findByText('Ended without a result. Something is missing: 2 · Hit a limit: 1')).toBeInTheDocument()
    expect(screen.getByText("author's word")).toBeInTheDocument()
    expect(screen.getByText("backfill's word")).toBeInTheDocument()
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
            verdict: 'rejected',
            verdict_reason: 'too_hard',
          },
          {
            id: 5,
            kind: 'story',
            status: 'done',
            judgement_mode: 'gate',
            run_id: null,
            candidates: 1,
            passed_version: 1,
            models: {},
            created: '2026-12-18T12:00:00Z',
            verdict: 'approved',
            verdict_reason: '',
          },
        ]),
      ),
    )
    openApp('/authoring')
    expect(await screen.findByText('no version passed')).toBeInTheDocument()
    expect(screen.getByText('rejected')).toBeInTheDocument()
    expect(screen.getByText('Too hard')).toBeInTheDocument()
    expect(screen.getByText('approved')).toBeInTheDocument()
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

  it('takes a verdict: a rejection needs a reason, words are optional, and it can be changed', async () => {
    const { user } = openApp('/authoring/3')
    const form = within(await screen.findByRole('form', { name: 'Give a verdict' }))
    await user.click(form.getByRole('button', { name: 'Save verdict' }))
    expect(form.getByText('Choose approve, edit or reject.')).toBeInTheDocument()

    await user.click(form.getByRole('radio', { name: /Reject/ }))
    expect(form.getByRole('combobox', { name: 'Version' })).toHaveValue('2') // the proposed one
    await user.click(form.getByRole('button', { name: 'Save verdict' }))
    expect(form.getByText('Choose the closest reason.')).toBeInTheDocument()
    expect(mock.verdicts).toEqual([])

    await user.selectOptions(form.getByRole('combobox', { name: 'Reason' }), 'Something is wrong')
    await user.type(form.getByRole('textbox', { name: 'In your words (optional)' }), 'Penguins do not fly.')
    await user.click(form.getByRole('button', { name: 'Save verdict' }))
    const given = within(await screen.findByRole('list', { name: 'Verdicts given' }))
    expect(given.getByText('rejected')).toBeInTheDocument()
    expect(given.getByText(/version 2, something is wrong/)).toBeInTheDocument()
    expect(given.getByText('Penguins do not fly.')).toBeInTheDocument()
    expect(screen.getByRole('radiogroup', { name: 'Change the verdict' })).toBeInTheDocument()
  })

  it('approves another version with no reason, and says so when it is refused', async () => {
    const { user } = openApp('/authoring/3')
    const form = within(await screen.findByRole('form', { name: 'Give a verdict' }))
    await user.click(form.getByRole('radio', { name: /Reject/ }))
    await user.selectOptions(form.getByRole('combobox', { name: 'Reason' }), 'Something is wrong')
    await user.click(form.getByRole('radio', { name: /Approve/ }))
    await user.selectOptions(form.getByRole('combobox', { name: 'Version' }), 'Version 1')
    server.use(http.post('*/api/authoring/3/verdicts', () => HttpResponse.json({ detail: 'It is gone.' }, { status: 400 }), { once: true }))
    await user.click(form.getByRole('button', { name: 'Save verdict' }))
    expect(await form.findAllByText(/It is gone/)).not.toHaveLength(0)
    await user.click(form.getByRole('button', { name: /Save verdict|Try again/ }))
    expect(await screen.findByRole('list', { name: 'Verdicts given' })).toHaveTextContent('version 1')
    expect(mock.verdicts[0]).toMatchObject({ verdict: 'approved', reason: '' }) // not the rejection's
  })

  it('shows a verdict another app sent, with what the edit changed, and asks nothing of a run with no version', async () => {
    const sent = { id: 1, version: 2, note: '', created: '2026-12-18T13:00:00Z' }
    server.use(
      http.get('*/api/authoring/3', () =>
        HttpResponse.json({
          ...authoringRunDoc,
          proposed_version: null,
          candidate_list: [authoringRunDoc.candidate_list[1]],
          verdicts: [
            { ...sent, id: 2, verdict: 'edited', reason: 'unclear', source: 'flashtap', diff: '-show me\n+find' },
            { ...sent, verdict: 'approved', reason: '', source: 'etch', diff: '' },
          ],
        }),
      ),
      http.get('*/api/authoring/4', () => HttpResponse.json({ ...authoringRunDoc, id: 4, candidate_list: [] })),
    )
    const { router } = openApp('/authoring/3')
    const given = within(await screen.findByRole('list', { name: 'Verdicts given' }))
    expect(given.getByText('used after an edit')).toBeInTheDocument()
    expect(given.getByText(/from Flashtap/)).toBeInTheDocument()
    expect(given.getByText(/from Etch/)).toBeInTheDocument()
    expect(given.getByLabelText('What the edit changed')).toHaveTextContent('+find')
    await router.navigate('/authoring/4')
    expect(await screen.findByRole('heading', { name: /run #4/ })).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: 'Versions' })).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Give a verdict' })).not.toBeInTheDocument()
  })
})
