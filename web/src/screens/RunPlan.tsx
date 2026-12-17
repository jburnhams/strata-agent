// The one question: "What was this diagram run started from, and what came before its first turn?"
import { DataView, Disclosure, Skeleton, TextLink, Thumbnail, useLoad } from 'strata-react'
import { api, keys } from '../api'

/** A diagram run's starting picture, the plan steps before its first turn (a layout, descriptions of the parts, an overview) and the parts drawn alone. */
export function RunPlan({ runId }: { runId: number }) {
  const load = useLoad({
    queryKey: keys.runPlan(runId),
    queryFn: () => api.get('/api/runs/{run_id}/plan', { path: { run_id: runId } }),
  })
  // Most runs started blank: nothing shows until it is known they did not (a failure still shows).
  if (load.status === 'loading') return null
  if (load.status === 'ready' && !load.data.start_sha256 && load.data.steps.length === 0 && load.data.parts.length === 0) return null
  return (
    <section aria-labelledby="plan-heading" className="grid gap-3">
      <h2 id="plan-heading" className="type-heading">
        Plan before the first turn
      </h2>
      <DataView state={load} isEmpty={() => false} empty={null} skeleton={<Skeleton className="h-40 w-full" />}>
        {plan => (
          <div className="grid gap-4">
            {plan.start_sha256 && (
              <figure className="grid max-w-xl gap-1">
                <figcaption className="type-body-sm font-medium text-muted-foreground">
                  {`Starting drawing${plan.start_model ? ` (${plan.start_model})` : ''}`}
                </figcaption>
                <a href={api.url(`/api/artifacts/${plan.start_sha256}/raw`)} target="_blank" rel="noreferrer">
                  <Thumbnail
                    src={api.url(`/api/artifacts/${plan.start_sha256}/raw`)}
                    alt="Starting drawing"
                    aspect="4/3"
                    fit="contain"
                    missing="Image unavailable"
                    className="w-full rounded-control border border-border bg-surface-sunken"
                  />
                </a>
              </figure>
            )}
            {plan.steps.map((step, n) => (
              <Disclosure key={`${step.role}-${n}`} summary={`Step ${n + 1}: ${step.role} (${step.model})`} defaultOpen={n === 0}>
                <div className="grid gap-2">
                  <p className="type-body-sm font-medium text-muted-foreground">Sent</p>
                  <pre className="overflow-x-auto whitespace-pre-wrap rounded-control bg-surface-sunken p-2 type-body-sm">{step.sent}</pre>
                  <p className="type-body-sm font-medium text-muted-foreground">Answered</p>
                  <pre className="overflow-x-auto whitespace-pre-wrap rounded-control bg-surface-sunken p-2 type-body-sm">
                    {step.answer}
                  </pre>
                </div>
              </Disclosure>
            ))}
            {plan.parts.length > 0 && (
              <div className="grid gap-2">
                <h3 className="type-label">Parts, each drawn on its own</h3>
                <ul className="grid gap-4 sm:grid-cols-3">
                  {plan.parts.map(part => (
                    <li key={part.run_id} className="grid min-w-0 gap-1">
                      <span className="type-body-sm font-medium text-muted-foreground">
                        {part.element} · <TextLink to={`/runs/${part.run_id}`}>#{part.run_id}</TextLink>
                      </span>
                      {part.sha256 ? (
                        <Thumbnail
                          src={api.url(`/api/artifacts/${part.sha256}/raw`)}
                          alt={`Part: ${part.element}`}
                          aspect="4/3"
                          fit="contain"
                          missing="Image unavailable"
                          className="w-full rounded-control border border-border bg-surface-sunken"
                        />
                      ) : (
                        <span className="type-body-sm text-muted-foreground">No drawing.</span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </DataView>
    </section>
  )
}
