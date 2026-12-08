import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { runsEmpty, runsError } from '../../src/mocks/handlers'
import { openApp, screen, waitFor } from '../utils/render'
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
  })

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

  it('says so when the pictures cannot be loaded', async () => {
    server.use(http.get('*/api/runs/:id/pictures', () => HttpResponse.json({ detail: 'Pictures are gone.' }, { status: 503 })))
    openApp('/runs/1')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })
})
