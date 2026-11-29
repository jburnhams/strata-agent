// The one question: "What happened in run #N, step by step?"
import { useParams } from 'react-router'
import { ButtonLink, DataView, EmptyState, format, Metric, MetricStrip, PageHeader, Skeleton, Status, useLoad } from 'strata-react'
import { api, type EventRecord, keys, statusTone } from '../api'

function EventRow({ ev }: { ev: EventRecord }) {
  const imageRefs = Array.isArray(ev.payload.image_refs) ? (ev.payload.image_refs as string[]) : []
  return (
    <li className="grid gap-2 border-b border-border py-3">
      <div className="flex flex-wrap items-baseline gap-3 type-body-sm">
        <span className="font-mono text-muted-foreground tabular-nums">#{ev.seq}</span>
        <span className="font-mono font-medium">{ev.kind}</span>
        <span className="text-muted-foreground tabular-nums">{format.dateTime(ev.created)}</span>
      </div>
      <pre className="overflow-x-auto rounded bg-muted p-2 font-mono type-body-sm">{JSON.stringify(ev.payload, null, 2)}</pre>
      {imageRefs.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {imageRefs.map(sha => (
            <img
              key={sha}
              src={api.url(`/api/artifacts/${sha}/raw`)}
              alt={`Artifact ${sha.slice(0, 8)}`}
              className="max-h-40 rounded border border-border"
            />
          ))}
        </div>
      )}
    </li>
  )
}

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

  return (
    <>
      <PageHeader
        title={`Run #${runId}`}
        scope="Immutable event ledger, token usage, and visual artifacts"
        actions={
          <div className="flex gap-2">
            <ButtonLink to="/" variant="outline">
              All runs
            </ButtonLink>
            <a
              href={api.url(`/api/runs/${runId}/trace`)}
              className="inline-flex h-(--control-h) items-center rounded border border-border px-3 type-body-sm"
            >
              traces.jsonl
            </a>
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
              <span className="font-mono type-body-sm">
                {r.template_name}@{r.template_version} · {r.resolved_model ?? r.model} ({r.priority})
              </span>
            </div>
            <MetricStrip label="Run metrics">
              <Metric label="Turns" value={format.integer(r.turns)} />
              <Metric label="Tokens in" value={format.integer(r.tokens_in)} />
              <Metric label="Cache read" value={format.integer(r.cache_read)} />
              <Metric label="Cost" value={`$${r.cost_usd.toFixed(4)}`} />
            </MetricStrip>
          </div>
        )}
      </DataView>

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
            <ol className="grid">
              {events.map(ev => (
                <EventRow key={ev.id} ev={ev} />
              ))}
            </ol>
          )}
        </DataView>
      </section>
    </>
  )
}
