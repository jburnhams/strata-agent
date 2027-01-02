import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { approvalFixture, channelFixture, questionFixture, spinoffFixture, runsEmpty, runsError } from '../../src/mocks/handlers'
import { openApp, screen, waitFor, within } from '../utils/render'
import { mock, server } from '../utils/server'

describe('Runs and Run Detail', () => {
  it('lists runs, queues a new run, removes one with undo, and opens run detail with artifacts', async () => {
    const { user } = openApp('/')
    expect(await screen.findByText(/3\s+runs, 1 parked on strata-models batches/)).toBeInTheDocument()
    expect(screen.getByText('waiting_llm (#412)')).toBeInTheDocument()

    // Validation error on blank prompt
    await user.click(screen.getByRole('button', { name: 'Queue run' }))
    const promptInput = screen.getByRole('textbox', { name: 'Task prompt' })
    expect(promptInput).toBeInvalid()

    // Queue a run
    await user.type(promptInput, 'Vectorise plate 9')
    await user.type(screen.getByRole('textbox', { name: 'Model (optional)' }), 'claude-opus')
    await user.click(screen.getByRole('button', { name: 'Queue run' }))
    expect(await screen.findByText(/#4 adhoc@1/)).toBeInTheDocument()

    // Remove run with Undo
    await user.click(screen.getByRole('button', { name: 'Remove run #4' }))
    expect(screen.queryByText(/#4 adhoc@1/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    expect(await screen.findByText(/#4 adhoc@1/)).toBeInTheDocument()

    // Schedule removal of #1, then navigate to Run #2 (which flushes #1's commit while MSW still has #1)
    await user.click(screen.getByRole('button', { name: 'Remove run #1' }))
    await user.click(screen.getByRole('link', { name: /#2 vectorise@2/ }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Run #2' })).toBeInTheDocument()
    expect(await screen.findByAltText(/Artifact cccccccc/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'traces.jsonl' })).toHaveAttribute('href', '/api/runs/2/trace')
    // A failed tool step says so in words, beside the tool's name.
    expect(screen.getByText('apply_candidate')).toBeInTheDocument()
    expect(screen.getByText('error')).toBeInTheDocument()
    // A cancelled input request is cancelled, not an error: a warning status, and the notice says what to check.
    expect(screen.getAllByText('cancelled')).toHaveLength(2)
    expect(screen.getByText(/confirm_publish asked for input, which no one answered/)).toBeInTheDocument()
    // With no tool name recorded, the notice still names the step, as "tool".
    expect(screen.getByText(/^tool asked for input, which no one answered/)).toBeInTheDocument()
    await waitFor(() => expect(mock.runs.find(r => r.id === 1)).toBeUndefined())
  }, 15_000) // many steps in one test: 2 to 4 s on an idle runner, past the 5 s default on a slow one

  it('shows a lost MCP task as an unknown outcome', async () => {
    mock.events[2] = [
      {
        id: 91,
        run_id: 2,
        seq: 1,
        kind: 'tool_result',
        created: '2026-12-05T10:00:00Z',
        payload: { name: 'vectorise_region', outcome: 'unknown', is_error: false },
      },
    ]
    openApp('/runs/2')
    expect(await screen.findByText('Outcome unknown')).toBeInTheDocument()
    expect(screen.queryByText('error')).not.toBeInTheDocument()
  })

  it('shows server refusal when queueing fails', async () => {
    server.use(http.post('*/api/runs', () => HttpResponse.json({ detail: 'budget exceeded', payload: null }, { status: 400 })))
    const { user } = openApp('/')
    await screen.findByText(/#3 vectorise@2/)
    await user.type(screen.getByRole('textbox', { name: 'Task prompt' }), 'fail me')
    await user.click(screen.getByRole('button', { name: 'Queue run' }))
    expect(await screen.findByText(/budget exceeded/, { selector: 'p' })).toBeInTheDocument()
  })

  it('shows empty state when no runs exist', async () => {
    server.use(runsEmpty)
    openApp('/')
    expect(await screen.findByText('No runs yet')).toBeInTheDocument()
  })

  it('shows error state when runs cannot be loaded', async () => {
    server.use(runsError)
    openApp('/')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })

  it('renders run detail with empty events', async () => {
    mock.events[1] = []
    openApp('/runs/1')
    expect(await screen.findByText('No events recorded')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText(/claude-opus/)).toBeInTheDocument())
  })

  it('says about what was paid for a run where that is known', async () => {
    mock.runs = mock.runs.map(r => (r.id === 1 ? { ...r, effective_cost_usd: 0.0123 } : r))
    openApp('/runs/1')
    expect(await screen.findByText('Paid (estimated)')).toBeInTheDocument()
    expect(screen.getByText('$0.0123')).toBeInTheDocument()
  })

  it('shows spawned subagents table and parent link when navigating into a child run', async () => {
    const childRun = {
      ...mock.runs[1],
      id: 99,
      parent_run_id: 2,
      resolved_model: null,
      model: 'claude-haiku-5-5-api',
      turns: 2,
      cost_usd: 0.0012,
    }
    mock.runs = [...mock.runs, childRun]
    mock.events[99] = []
    const { user } = openApp('/runs/2')
    expect(await screen.findByRole('heading', { level: 2, name: 'Subagents' })).toBeInTheDocument()
    const childLink = await screen.findByRole('link', { name: '#99' })
    await user.click(childLink)
    expect(await screen.findByRole('heading', { level: 1, name: 'Run #99' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Parent run #2' })).toHaveAttribute('href', '/runs/2')
  })

  it('shows the pictures a run was given and made, labelled, each opening full size', async () => {
    mock.pictures = {
      1: [
        { sha256: 'a'.repeat(64), label: 'Original' },
        { sha256: 'b'.repeat(64), label: 'Final drawing' },
      ],
    }
    openApp('/runs/1')
    const final = await screen.findByRole('img', { name: 'Final drawing' })
    expect(final.closest('a')?.getAttribute('href')).toContain(`/api/artifacts/${'b'.repeat(64)}/raw`)
    expect(screen.getByRole('img', { name: 'Original' })).toBeInTheDocument()
  })

  it('shows what a diagram run was started from: the starting drawing, the steps before its first turn and its parts', async () => {
    mock.plans = {
      1: {
        start_sha256: 'c'.repeat(64),
        start_model: 'layout:planner',
        steps: [
          { role: 'layout', model: 'planner', sent: 'Picture: a hen', answer: '{"blocks": []}' },
          { role: 'components', model: 'planner', sent: 'Describe each', answer: 'A cream hen.' },
        ],
        parts: [
          { element: 'hen', run_id: 99, sha256: 'd'.repeat(64) },
          { element: 'barn', run_id: 100, sha256: null },
        ],
      },
    }
    openApp('/runs/1')
    expect(await screen.findByRole('heading', { name: 'Plan before the first turn' })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: 'Starting drawing' })).toBeInTheDocument()
    expect(screen.getByText('Picture: a hen')).toBeInTheDocument()
    expect(screen.getByText('{"blocks": []}')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Part: hen' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '#99' })).toHaveAttribute('href', '/runs/99')
    expect(screen.getByText('No drawing.')).toBeInTheDocument()
  })

  it('has no plan section for a run that started blank', async () => {
    openApp('/runs/1')
    await screen.findByRole('heading', { level: 1, name: 'Run #1' })
    expect(screen.queryByRole('heading', { name: 'Plan before the first turn' })).not.toBeInTheDocument()
  })

  it('says so when the pictures cannot be loaded', async () => {
    server.use(http.get('*/api/runs/:id/pictures', () => HttpResponse.json({ detail: 'Pictures are gone.' }, { status: 503 })))
    openApp('/runs/1')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })
})

describe('A run waiting for a person', () => {
  it('shows the question, sends the answer bound to it, and shows it answered', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [questionFixture(3)]
    const { user } = openApp('/runs/3')

    expect(await screen.findByText('Which colour should the sky be?')).toBeInTheDocument()
    expect(screen.getByText('The brief says both blue and grey.')).toBeInTheDocument()
    // The question is the one thing to do here: its button is the page's one filled button.
    await user.click(screen.getByRole('button', { name: 'Send answer' }))
    expect(await screen.findByText('Choose an option or write an answer.')).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Grey' }))
    await user.type(screen.getByRole('textbox', { name: 'Add a note (optional)' }), 'Slightly darker')
    await user.click(screen.getByRole('button', { name: 'Send answer' }))

    expect(await screen.findByText('Answered')).toBeInTheDocument()
    expect(screen.getByText('Grey. Slightly darker')).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: "Answer the run's question" })).not.toBeInTheDocument()
    expect(mock.runs.find(r => r.id === 3)?.status).toBe('queued')
  })

  it('shows the action an approval covers, and a yes links the run that takes it', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [approvalFixture(3)]
    const { user } = openApp('/runs/3')

    expect(await screen.findByText('Push the typo fix?')).toBeInTheDocument()
    expect(screen.getByText('origin/main')).toBeInTheDocument()
    expect(screen.getByText('git push origin HEAD:main')).toBeInTheDocument()
    expect(screen.getByText('Files: notes.md')).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: 'Approve' }))
    await user.click(screen.getByRole('button', { name: 'Send reply' }))

    expect(await screen.findByRole('link', { name: 'run #9 was started to take the action' })).toHaveAttribute(
      'href',
      expect.stringContaining('/runs/9'),
    )
    expect(mock.runs.find(r => r.id === 3)?.status).toBe('done')
    expect(mock.runs.find(r => r.id === 9)?.status).toBe('queued')
  })

  it('shows where a question was also posted and who said what there', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [channelFixture(3)]
    openApp('/runs/3')
    expect(await screen.findByText(/Channel octo\/app#7/)).toBeInTheDocument()
    const replies = within(screen.getByRole('list', { name: 'Replies on the channel' }))
    expect(replies.getByText(/noted, cannot answer/)).toBeInTheDocument()
    expect(replies.getByText(/ignored/)).toBeInTheDocument()
    expect(screen.getByText(/from the pull request author, ada, members of acme\/core/)).toBeInTheDocument()
    expect(screen.queryByText(/recorded there too/)).not.toBeInTheDocument()
  })

  it('names the person who answered on the channel', async () => {
    mock.questions[3] = [channelFixture(3, 'resolved')]
    openApp('/runs/3')
    expect(await screen.findByText(/Grey \(octo\)/)).toBeInTheDocument()
    expect(screen.getByText(/can answer/)).toBeInTheDocument()
    expect(screen.getByText(/came after the question closed, resumed nothing/)).toBeInTheDocument()
    expect(screen.getByText(/How it ended is recorded there too/)).toBeInTheDocument()
  })

  it('says which rules name who may answer, and that an answer on the run page is kept beside the channel replies', async () => {
    const gate = channelFixture(3, 'resolved')
    mock.questions[3] = [
      {
        ...gate,
        principal_set: ['principal', 'requested_by', 'trigger_owner', 'issue_reporter', 'issue_assignee'],
        replies: [{ ...gate.replies[0], id: 9, channel: 'ui', author: 'owner', sender: 'principal', acted_on: true }],
      },
    ]
    openApp('/runs/3')
    expect(await screen.findByText(/the people allowed to direct the bot, whoever requested the run/)).toBeInTheDocument()
    expect(screen.getByText(/the issue reporter, the issue assignees/)).toBeInTheDocument()
    expect(screen.getByText(/answered on the run page/)).toBeInTheDocument()
  })

  it('a decline puts the asking run back in the queue', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [approvalFixture(3)]
    const { user } = openApp('/runs/3')
    await user.click(await screen.findByRole('radio', { name: 'Decline' }))
    await user.click(screen.getByRole('button', { name: 'Send reply' }))
    expect(await screen.findByText('Answered')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /started to take the action/ })).not.toBeInTheDocument()
    expect(mock.runs.find(r => r.id === 3)?.status).toBe('queued')
  })

  it('says why a stale answer was refused and keeps the question', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [{ ...questionFixture(3), bound_digest: 'c'.repeat(64) }]
    server.use(
      http.post('*/api/questions/:id/replies', () =>
        HttpResponse.json({ detail: 'This question is no longer open for that answer.' }, { status: 400 }),
      ),
    )
    const { user } = openApp('/runs/3')
    await user.type(await screen.findByRole('textbox', { name: 'Add a note (optional)' }), 'Blue please')
    await user.click(screen.getByRole('button', { name: 'Send answer' }))
    expect((await screen.findAllByText(/This question is no longer open for that answer/)).length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('shows an expired question without a form, and no section for a run that asked nothing', async () => {
    mock.questions[3] = [questionFixture(3, 'expired')]
    const { unmount } = openApp('/runs/3')
    expect(await screen.findByText('Expired')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Send answer' })).not.toBeInTheDocument()
    unmount()

    mock.questions = {}
    openApp('/runs/2')
    await screen.findByRole('heading', { level: 1, name: 'Run #2' })
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Questions' })).not.toBeInTheDocument())
  })

  it('takes a free-text answer to a question with no options, and an option alone', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [{ ...questionFixture(3), options: [] }]
    const { user } = openApp('/runs/3')
    await user.click(await screen.findByRole('button', { name: 'Send answer' }))
    expect(await screen.findByText('Choose an option or write an answer.')).toBeInTheDocument()
    await user.type(screen.getByRole('textbox', { name: 'Your answer' }), 'A pale grey')
    await user.click(screen.getByRole('button', { name: 'Send answer' }))
    expect(await screen.findByText('Answered')).toBeInTheDocument()
    expect(screen.getByText('A pale grey')).toBeInTheDocument()
  })

  it('sends an option with no note', async () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [questionFixture(3)]
    const { user } = openApp('/runs/3')
    await user.click(await screen.findByRole('radio', { name: 'Blue' }))
    await user.click(screen.getByRole('button', { name: 'Send answer' }))
    expect(await screen.findByText('Answered')).toBeInTheDocument()
    expect(screen.getByText('Blue')).toBeInTheDocument()
  })
})

describe('Work a run proposed', () => {
  it('has no section for a run that proposed nothing', async () => {
    openApp('/runs/2')
    await screen.findByRole('heading', { level: 1, name: 'Run #2' })
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Proposed work' })).not.toBeInTheDocument())
  })

  it('names a proposal waiting on you, and approving starts it', async () => {
    mock.spinoffs[2] = [spinoffFixture(2)]
    const { user } = openApp('/runs/2')
    const list = await screen.findByRole('list', { name: 'Proposed work' })
    expect(within(list).getByText('Update the parser docs')).toBeInTheDocument()
    expect(within(list).getByText('Waiting for you')).toBeInTheDocument()
    expect(within(list).getByText('It finished its own part, and this also needs doing.')).toBeInTheDocument()
    expect(within(list).getByText('Where: docs/')).toBeInTheDocument()
    expect(within(list).getByText(/Starts only if you approve/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Start this work' }))
    const started = await within(list).findByRole('link', { name: 'Run #11' })
    expect(started).toHaveAttribute('href', '/runs/11')
    expect(within(list).queryByRole('button', { name: 'Start this work' })).not.toBeInTheDocument()
    expect(mock.spinoffs[2]?.[0]?.decision).toBe('approve')
  })

  it('drops a proposal you do not want started', async () => {
    mock.spinoffs[2] = [{ ...spinoffFixture(2), relation: 'blocks_this' }]
    const { user } = openApp('/runs/2')
    expect(await screen.findByText('It could not finish without this.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Do not start' }))
    expect(await screen.findByText('You chose not to start it.')).toBeInTheDocument()
    expect(mock.spinoffs[2]?.[0]?.decision).toBe('reject')
  })

  it('says why a proposal was refused, and shows the work that started by itself', async () => {
    mock.spinoffs[2] = [spinoffFixture(2, 'declined'), { ...spinoffFixture(2, 'started'), id: 2, title: 'Fix the lexer' }]
    openApp('/runs/2')
    expect(await screen.findByText('Not started: work that was itself spun off may not spin off more.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start this work' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Run #11' })).toBeInTheDocument()
  })

  it('says so when nobody answered in time, or the approval was cancelled, or the reason is not one it knows', async () => {
    mock.spinoffs[2] = [
      spinoffFixture(2, 'dropped'),
      { ...spinoffFixture(2, 'dropped'), id: 2, gate_state: 'cancelled', title: 'Cancelled one' },
      { ...spinoffFixture(2, 'declined'), id: 3, reason: 'something_new', title: 'Odd one' },
      { ...spinoffFixture(2, 'declined'), id: 4, reason: null, title: 'Reasonless one' },
    ]
    openApp('/runs/2')
    expect(await screen.findByText('Nobody answered in time, so it was dropped.')).toBeInTheDocument()
    expect(screen.getByText('The approval was cancelled, so it was dropped.')).toBeInTheDocument()
    expect(screen.getAllByText('Not started.')).toHaveLength(2)
  })

  it('shows the sentence when the server refuses an answer', async () => {
    mock.spinoffs[2] = [{ ...spinoffFixture(2), bound_digest: 'e'.repeat(64) }]
    const answered: (string | undefined)[] = []
    server.use(
      http.post('*/api/gates/:id/replies', async ({ request }) => {
        answered.push(((await request.json()) as { option_id?: string }).option_id)
        return HttpResponse.json({ detail: 'This approval is no longer open for that proposal.' }, { status: 400 })
      }),
    )
    const { user } = openApp('/runs/2')
    await user.click(await screen.findByRole('button', { name: 'Start this work' }))
    expect((await screen.findAllByText(/This approval is no longer open for that proposal/)).length).toBeGreaterThan(0)
    await user.click(screen.getByRole('button', { name: 'Do not start' }))
    // The second press is its own request, refused the same way (the message alone would still be there from the first).
    await waitFor(() => expect(answered).toEqual(['approve', 'reject']))
    await waitFor(() => expect(screen.getAllByText(/This approval is no longer open for that proposal/)).toHaveLength(2)) // one under each button's error
  })

  it('filters runs by what ran them', async () => {
    mock.runs[0] = { ...mock.runs[0], model: 'small-fast', resolved_model: 'google-ai-plan/gemini-helium' }
    openApp('/?runner=acp')
    expect(await screen.findByText('google-ai-plan/gemini-helium')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /#2 / })).not.toBeInTheDocument()
  })

  it('says when nothing matches the filter', async () => {
    openApp('/?runner=agy')
    expect(await screen.findByText('No runs match')).toBeInTheDocument()
  })

  it.each([
    ['agy', 'agy/gemini-helium'],
    ['claude-code', 'claude-code/sonnet'],
    ['codex', 'codex/gpt-6-luna'],
    ['opencode', 'google-ai-plan/gemini-helium'],
    ['strata-models', 'claude-haiku'],
  ])('keeps only the runs of %s', async (runner, model) => {
    mock.runs[0] = { ...mock.runs[0], model, resolved_model: null }
    openApp(`/?runner=${runner}`)
    expect((await screen.findAllByText(model)).length).toBeGreaterThan(0)
  })
})
