// The one question: "What happened in run #N, step by step?"
import { useParams } from 'react-router'
import {
  ButtonLink,
  type Column,
  DataTable,
  DataView,
  EmptyState,
  EventLog,
  format,
  InputRequestNotice,
  Metric,
  MetricStrip,
  PageHeader,
  Skeleton,
  Status,
  TextLink,
  Thumbnail,
  useLoad,
} from 'strata-react'
import { api, keys, type RunSummary, statusTone } from '../api'
import { RunPlan } from './RunPlan'
import { RunQuestions } from './RunQuestions'
import { RunSpinoffs } from './RunSpinoffs'

/** The list cost, saying so when some requests had no price: a bare $0 would read as free. */
export function describeListCost(r: { list_cost_usd: number; unpriced_requests: number }): string {
  const cost = format.currency(r.list_cost_usd, { decimals: 4 })
  if (r.unpriced_requests === 0) return cost
  const unpriced = `${format.integer(r.unpriced_requests)} unpriced ${r.unpriced_requests === 1 ? 'request' : 'requests'}`
  return r.list_cost_usd === 0 ? unpriced : `${cost} + ${unpriced}`
}

const subagentColumns: Column<RunSummary>[] = [
  {
    key: 'id',
    header: 'Run',
    value: child => child.id,
    cell: child => <TextLink to={`/runs/${child.id}`}>#{child.id}</TextLink>,
  },
  {
    key: 'status',
    header: 'Status',
    value: child => child.status,
    cell: child => <Status tone={statusTone(child.status)}>{child.status}</Status>,
  },
  {
    key: 'model',
    header: 'Model',
    value: child => child.resolved_model ?? child.model,
    cell: child => <span className="font-mono type-body-sm">{child.resolved_model ?? child.model}</span>,
  },
  {
    key: 'turns',
    header: 'Turns',
    value: child => child.turns,
    numeric: true,
    cell: child => format.integer(child.turns),
  },
  {
    key: 'cost',
    header: 'Cost',
    value: child => child.cost_usd,
    numeric: true,
    cell: child => format.currency(child.cost_usd, { decimals: 4 }),
  },
]

export function RunDetailScreen() {
  const params = useParams()
  const runId = Number(params.id)
  const runLoad = useLoad({
    queryKey: keys.run(runId),
    queryFn: () => api.get('/api/runs/{run_id}', { path: { run_id: runId } }),
  })
  const eventsLoad = useLoad({
    queryKey: keys.runEvents(runId),
    queryFn: () => api.get('/api/runs/{run_id}/events', { path: { run_id: runId } }),
  })
  const picturesLoad = useLoad({
    queryKey: keys.runPictures(runId),
    queryFn: () => api.get('/api/runs/{run_id}/pictures', { path: { run_id: runId } }),
  })
  const childrenLoad = useLoad({
    queryKey: keys.runChildren(runId),
    queryFn: () => api.get('/api/runs/{run_id}/children', { path: { run_id: runId } }),
  })
  const parentRunId = runLoad.status === 'ready' ? runLoad.data.parent_run_id : null

  return (
    <>
      <PageHeader
        title={`Run #${runId}`}
        scope="Immutable event ledger, token usage, and visual artifacts"
        actions={
          <div className="flex flex-wrap gap-2">
            {parentRunId != null && (
              <ButtonLink to={`/runs/${parentRunId}`} variant="outline">
                Parent run #{parentRunId}
              </ButtonLink>
            )}
            <ButtonLink to="/" variant="outline">
              All runs
            </ButtonLink>
            <ButtonLink href={api.url(`/api/runs/${runId}/trace`)} download variant="outline">
              traces.jsonl
            </ButtonLink>
          </div>
        }
      />

      <DataView
        state={runLoad}
        isEmpty={() => false}
        skeleton={<Skeleton className="h-24 w-full" />}
        empty={<EmptyState title="Run not found">This run does not exist.</EmptyState>}
      >
        {r => (
          <div className="grid gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <Status tone={statusTone(r.status)}>{r.status}</Status>
              {r.digest?.high_friction && <Status tone="warning">high friction</Status>}
              <span className="font-mono type-body-sm">
                {r.template_name}@{r.template_version} · {r.resolved_model ?? r.model} ({r.priority})
              </span>
            </div>
            <MetricStrip label="Run metrics">
              <Metric label="Turns" value={format.integer(r.turns)} />
              <Metric label="Tokens in" value={format.integer(r.tokens_in)} />
              <Metric label="Cache read" value={format.integer(r.cache_read)} />
              <Metric label="Cost" value={format.currency(r.cost_usd, { decimals: 4 })} />
              <Metric label="List cost (calculated)" value={describeListCost(r)} />
              {r.effective_cost_usd != null && (
                <Metric label="Paid (estimated)" value={format.currency(r.effective_cost_usd, { decimals: 4 })} />
              )}
            </MetricStrip>
            {r.digest && (
              <MetricStrip label="Run digest">
                <Metric label="Tool calls" value={format.integer(r.digest.tool_calls)} />
                <Metric label="Tool errors" value={format.integer(r.digest.tool_errors)} />
                <Metric label="Rollbacks" value={format.integer(r.digest.rollbacks)} />
                <Metric label="Subagents" value={format.integer(r.digest.subagents_spawned)} />
                <Metric label="Monitor notes" value={format.integer(r.digest.monitor_notes)} />
                <Metric label="Problems" value={format.integer(r.digest.problems_reported)} />
                <Metric label="Learnings" value={format.integer(r.digest.learnings_captured)} />
              </MetricStrip>
            )}
          </div>
        )}
      </DataView>

      {/* A run parked on a question needs the person before anything else on this page. */}
      <RunQuestions runId={runId} />
      <RunSpinoffs runId={runId} />
      <RunPlan runId={runId} />

      {/* Most runs have no pictures, so once that is known the section goes. */}
      {!(picturesLoad.status === 'ready' && picturesLoad.data.length === 0) && (
        <section aria-labelledby="pictures-heading" className="grid gap-3">
          <h2 id="pictures-heading" className="type-heading">
            Pictures
          </h2>
          <DataView
            state={picturesLoad}
            isEmpty={rows => rows.length === 0}
            skeleton={<Skeleton className="h-40 w-full" />}
            empty={<EmptyState title="No pictures">This run was given and made none.</EmptyState>}
          >
            {pictures => (
              <ul className="grid gap-4 sm:grid-cols-2">
                {pictures.map(picture => (
                  <li key={`${picture.label}-${picture.sha256}`} className="grid min-w-0 gap-1">
                    <span className="type-body-sm font-medium text-muted-foreground">{picture.label}</span>
                    <a href={api.url(`/api/artifacts/${picture.sha256}/raw`)} target="_blank" rel="noreferrer">
                      <Thumbnail
                        src={api.url(`/api/artifacts/${picture.sha256}/raw`)}
                        alt={picture.label}
                        aspect="4/3"
                        fit="contain"
                        missing="Image unavailable"
                        className="w-full rounded-control border border-border bg-surface-sunken"
                      />
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </DataView>
        </section>
      )}

      <section aria-labelledby="subagents-heading" className="grid gap-3">
        <h2 id="subagents-heading" className="type-heading">
          Subagents
        </h2>
        <DataView
          state={childrenLoad}
          isEmpty={rows => rows.length === 0}
          skeleton={<Skeleton className="h-20 w-full" />}
          empty={<EmptyState title="No subagents spawned">This run did not spawn any child runs.</EmptyState>}
        >
          {children => <DataTable caption="Subagent runs" rows={children} rowKey={child => String(child.id)} columns={subagentColumns} />}
        </DataView>
      </section>

      <section aria-labelledby="events-heading" className="grid gap-3">
        <h2 id="events-heading" className="type-heading">
          Events
        </h2>
        <DataView
          state={eventsLoad}
          isEmpty={rows => rows.length === 0}
          skeleton={<Skeleton className="h-40 w-full" />}
          empty={<EmptyState title="No events recorded">This run has no events yet.</EmptyState>}
        >
          {events => (
            <EventLog
              label="Run events"
              entries={events.map(ev => {
                const audioRefs = Array.isArray(ev.payload.audio_refs) ? (ev.payload.audio_refs as string[]) : []
                const imageRefs = Array.isArray(ev.payload.image_refs) ? (ev.payload.image_refs as string[]) : []
                // A tool step reads as its name and, for a failure, a status word; the rest stays in the payload.
                const name = typeof ev.payload.name === 'string' ? ev.payload.name : undefined
                const unknown = ev.kind === 'tool_result' && ev.payload.outcome === 'unknown'
                const failed = ev.kind === 'tool_result' && ev.payload.is_error === true
                // A tool that asked for input and got none was cancelled, not broken: the call may have done part of
                // its work, so the notice says what to check before a rerun. The engine keeps `is_error` on it.
                const cancelled = ev.kind === 'tool_result' && ev.payload.input_cancelled === true
                return {
                  id: ev.id,
                  seq: ev.seq,
                  kind: ev.kind,
                  summary: name,
                  status: unknown ? 'Outcome unknown' : cancelled ? 'cancelled' : failed ? 'error' : undefined,
                  tone: unknown || cancelled ? 'warning' : failed ? 'danger' : undefined,
                  // Audio the agent heard plays in place, as its pictures show (a stand-in until strata-react's EventLog takes audio).
                  detail: cancelled ? (
                    <InputRequestNotice tool={name ?? 'tool'} outcome="cancelled" />
                  ) : audioRefs.length > 0 ? (
                    <div className="grid gap-1">
                      {audioRefs.map(sha => (
                        <audio
                          key={sha}
                          controls
                          preload="none"
                          src={api.url(`/api/artifacts/${sha}/raw`)}
                          aria-label={`Audio ${sha.slice(0, 8)}`}
                        />
                      ))}
                    </div>
                  ) : undefined,
                  at: ev.created,
                  payload: ev.payload,
                  images: imageRefs.map(sha => ({
                    src: api.url(`/api/artifacts/${sha}/raw`),
                    alt: `Artifact ${sha.slice(0, 8)}`,
                    href: api.url(`/api/artifacts/${sha}/raw`),
                  })),
                }
              })}
            />
          )}
        </DataView>
      </section>
    </>
  )
}
