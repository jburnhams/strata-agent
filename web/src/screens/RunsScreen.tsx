// The one question: "What agent runs exist, which are parked on a batch, and how much have they cost?"
import { useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import {
  AsyncButton,
  type Column,
  DataTable,
  DataView,
  EmptyState,
  Field,
  FilterBar,
  format,
  Input,
  Metric,
  MetricStrip,
  PageHeader,
  RowAction,
  Status,
  TableSkeleton,
  TextLink,
  UndoBar,
  useAsyncAction,
  useLoad,
  useSearchParam,
  useUndoable,
} from 'strata-react'
import { api, keys, type RunSummary, statusTone } from '../api'

export function describeRuns(runs: RunSummary[]): string {
  if (runs.length === 0) return 'No runs recorded yet. Queue the first one below.'
  const waiting = runs.filter(r => r.status === 'waiting_llm').length
  const totalCost = runs.reduce((acc, r) => acc + r.cost_usd, 0)
  return `${format.count(runs.length, 'run')}, ${waiting} parked on strata-models batches, ${format.currency(totalCost, { decimals: 4 })} total spend.`
}

// An ACP agent's model ids; every other id is a strata-models one (some of those have a slash too).
const AGENTS = [
  { value: 'opencode', label: 'OpenCode', prefixes: ['opencode-go/', 'opencode/', 'google-ai-plan/'] },
  { value: 'agy', label: 'agy', prefixes: ['agy/'] },
  { value: 'claude-code', label: 'Claude Code', prefixes: ['claude-code/'] },
  { value: 'codex', label: 'Codex', prefixes: ['codex/'] },
]

export function runnerOf(run: Pick<RunSummary, 'model' | 'resolved_model'>): string {
  const model = run.resolved_model ?? run.model
  return AGENTS.find(a => a.prefixes.some(p => model.startsWith(p)))?.value ?? 'strata-models'
}

const RUNNERS = [
  { value: 'acp', label: 'Any ACP agent' },
  ...AGENTS.map(({ value, label }) => ({ value, label })),
  { value: 'strata-models', label: 'strata-models' },
]

const matches = (run: RunSummary, runner: string) =>
  !runner || (runner === 'acp' ? runnerOf(run) !== 'strata-models' : runnerOf(run) === runner)

export function RunsScreen() {
  const [runner] = useSearchParam<string>('runner', { default: '' })
  const queryClient = useQueryClient()
  const load = useLoad({ queryKey: keys.runs, queryFn: () => api.get('/api/runs') })
  const [prompt, setPrompt] = useState('')
  const [model, setModel] = useState('')
  const remove = useUndoable()

  const scheduleRemove = (run: RunSummary) => {
    remove.schedule({
      id: String(run.id),
      message: `Removed run #${run.id}.`,
      failure: `Run #${run.id} is back: the removal did not go through.`,
      commit: async () => {
        await api.delete('/api/runs/{run_id}', { path: { run_id: run.id } })
        await queryClient.invalidateQueries({ queryKey: keys.runs })
        await queryClient.invalidateQueries({ queryKey: keys.system })
      },
    })
  }

  const queue = useAsyncAction(
    async () => {
      await api.post('/api/runs', {
        json: {
          initial_user_message: prompt.trim(),
          model: model.trim() || null,
        },
      })
      setPrompt('')
      setModel('')
      await queryClient.invalidateQueries({ queryKey: keys.runs })
      await queryClient.invalidateQueries({ queryKey: keys.system })
    },
    {
      validate: () => ({
        prompt: prompt.trim() ? undefined : 'Enter a task prompt for the run.',
      }),
    },
  )

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void queue.run()
  }

  const columns: Column<RunSummary>[] = [
    {
      key: 'id',
      header: 'Run',
      value: r => r.id,
      cell: r => (
        <TextLink to={`/runs/${r.id}`}>
          #{r.id} {r.template_name}@{r.template_version}
        </TextLink>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      value: r => r.status,
      cell: r => (
        <div className="flex flex-wrap items-center gap-2">
          <Status tone={statusTone(r.status)}>
            {r.status === 'waiting_llm' && r.pending_llm_job_id !== null ? `waiting_llm (#${r.pending_llm_job_id})` : r.status}
          </Status>
          {r.digest?.high_friction && <Status tone="warning">friction</Status>}
        </div>
      ),
    },
    {
      key: 'model',
      header: 'Model',
      value: r => r.model,
      cell: r => (
        <span className="font-mono">
          {r.model}
          {r.resolved_model && r.resolved_model !== r.model && <span className="block text-muted">{r.resolved_model}</span>}
        </span>
      ),
    },
    { key: 'priority', header: 'Priority', value: r => r.priority },
    { key: 'turns', header: 'Turns', value: r => r.turns, numeric: true, cell: r => format.integer(r.turns) },
    { key: 'cost', header: 'Cost', value: r => r.cost_usd, numeric: true, cell: r => format.currency(r.cost_usd, { decimals: 4 }) },
    { key: 'created', header: 'Created', value: r => r.created, cell: r => format.dateTime(r.created) },
    {
      key: 'actions',
      header: 'Actions',
      hideHeader: true,
      cell: r => <RowAction label="Remove" subject={`run #${r.id}`} onClick={() => scheduleRemove(r)} />,
    },
  ]

  const visible = load.status === 'ready' ? load.data.filter(r => !remove.isRemoved(String(r.id)) && matches(r, runner)) : []
  const waitingCount = visible.filter(r => r.status === 'waiting_llm').length
  const totalCost = visible.reduce((acc, r) => acc + r.cost_usd, 0)

  return (
    <>
      <PageHeader
        title="Runs"
        scope="Keel Core executions backed by strata-models"
        finding={load.status === 'ready' ? { text: describeRuns(visible) } : undefined}
      />

      {load.status === 'ready' && (
        <MetricStrip label="Run summary">
          <Metric label="Runs" value={format.integer(visible.length)} />
          <Metric label="Parked on batch" value={format.integer(waitingCount)} />
          <Metric label="Total spend" value={format.currency(totalCost, { decimals: 4 })} />
        </MetricStrip>
      )}

      <form onSubmit={onSubmit} noValidate className="grid max-w-2xl gap-4">
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Field label="Task prompt" error={queue.fieldErrors.prompt}>
              <Input
                value={prompt}
                placeholder="Vectorise plate 12 with clean curve policy"
                onChange={e => {
                  setPrompt(e.target.value)
                  queue.clearFieldError('prompt')
                }}
              />
            </Field>
          </div>
          <Field label="Model (optional)">
            <Input value={model} placeholder="claude-haiku" onChange={e => setModel(e.target.value)} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <AsyncButton
            type="submit"
            variant="default"
            phase={queue.phase}
            error={queue.error}
            labels={{ idle: 'Queue run', pending: 'Queueing…', done: 'Queued' }}
          />
          {queue.phase === 'error' && <p className="type-body-sm text-danger">{queue.error}</p>}
        </div>
      </form>

      <FilterBar label="Filter runs" fields={[{ param: 'runner', label: 'Ran by', any: 'Anything', options: RUNNERS }]} />

      <DataView
        state={load}
        isEmpty={() => visible.length === 0}
        skeleton={<TableSkeleton columns={7} rows={5} />}
        empty={
          runner ? (
            <EmptyState title="No runs match">Choose another option under Ran by.</EmptyState>
          ) : (
            <EmptyState title="No runs yet">Queue a run above or from the CLI with ./strata-agent run.</EmptyState>
          )
        }
      >
        {() => <DataTable caption="Recorded runs" rows={visible} rowKey={r => String(r.id)} columns={columns} sortParam="sort" />}
      </DataView>

      <UndoBar undoable={remove} />
    </>
  )
}
