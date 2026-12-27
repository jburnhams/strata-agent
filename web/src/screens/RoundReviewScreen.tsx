// The one question: "Is each finding about this kind of round right, on the board and the sound the reviewer met?"
// The reviewer's pictures and clips come from the review's saved kit (src/strataagent/roundreview/saved.py), so every
// board is shown and every line the round says can be played, with what the speech model heard beside it.
import { useParams } from 'react-router'
import { ButtonLink, DataView, EmptyState, format, Metric, MetricStrip, PageHeader, Skeleton, Status, useLoad } from 'strata-react'
import { api, keys, type RoundReviewDoc, type RoundView } from '../api'

type Finding = RoundReviewDoc['finding_list'][number]
const tones = { blocker: 'danger', major: 'warning', minor: 'neutral', nit: 'neutral' } as const

const raw = (sha: string) => api.url(`/api/artifacts/${sha}/raw`)

function FindingCard({ f }: { f: Finding }) {
  return (
    <article className="grid gap-1 rounded-lg border border-line p-4" aria-label={f.title}>
      <div className="flex flex-wrap items-center gap-2">
        <Status tone={tones[f.severity]}>{f.severity}</Status>
        <span className="font-mono type-body-sm text-ink-soft">{f.category}</span>
        {f.round === 'kind' ? (
          <span className="type-body-sm">whole kind</span>
        ) : (
          <a className="font-mono type-body-sm underline" href={`#${f.round}`}>
            {f.round}
          </a>
        )}
        <span className="type-body-sm text-ink-soft">confidence {f.confidence}</span>
      </div>
      <h3 className="type-title-sm">{f.title}</h3>
      <p>{f.body}</p>
      <p className="type-body-sm text-ink-soft">Evidence: {f.evidence}</p>
      {f.suggestion && <p className="type-body-sm text-ink-soft">Suggestion: {f.suggestion}</p>}
    </article>
  )
}

function Round({ r, findings }: { r: RoundView; findings: Finding[] }) {
  return (
    <section id={r.id} className="grid gap-3 rounded-lg border border-line p-4" aria-label={r.id}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="type-title-sm font-mono">{r.id}</h3>
        {r.tried_right !== null && (
          <Status tone={r.tried_right ? 'success' : 'warning'}>{`reviewer's first try ${r.tried_right ? 'right' : 'wrong'}`}</Status>
        )}
        {r.solver && (
          <Status
            tone={r.solver.agrees_with_key ? 'success' : 'danger'}
          >{`blind solver ${r.solver.agrees_with_key ? 'agrees' : 'disagrees'}${r.solver.sure === false ? ', unsure' : ''}`}</Status>
        )}
        {findings.map(f => (
          <Status key={f.title} tone={tones[f.severity]}>
            {f.category}
          </Status>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {r.shot ? (
          <a href={raw(r.shot)} target="_blank" rel="noreferrer">
            <img className="w-full rounded border border-line" src={raw(r.shot)} alt={`Board of ${r.id}`} />
          </a>
        ) : (
          <EmptyState title="No screenshot">This kit had none for the round.</EmptyState>
        )}
        <div className="grid content-start gap-3">
          <pre className="whitespace-pre-wrap type-body-sm">{r.seen}</pre>
          <div className="grid gap-2" aria-label={`Lines said in ${r.id}`}>
            {r.said.map(x => (
              <div key={x.line} className="grid gap-1">
                <span className="type-body-sm">
                  {x.before_answer ? 'Said before an answer' : 'Said after a tap'}: “{x.line}”
                  {x.seconds != null && <span className="text-ink-soft"> ({format.decimal(x.seconds)} s)</span>}
                </span>
                {x.clips.length === 0 ? (
                  <span className="type-body-sm text-ink-soft">no clip: the browser's own voice says it</span>
                ) : (
                  x.clips.map(c => <audio key={c} controls preload="none" src={raw(c)} aria-label={`Clip of “${x.line}”`} />)
                )}
                {x.heard != null && <span className="type-body-sm text-ink-soft">Speech model heard: “{x.heard}”</span>}
              </div>
            ))}
          </div>
        </div>
      </div>
      <details>
        <summary className="cursor-pointer type-body-sm">Key and every tile's feedback</summary>
        <pre className="whitespace-pre-wrap type-body-sm">{r.key}</pre>
        {r.solver && <pre className="whitespace-pre-wrap type-body-sm">Solver: {JSON.stringify(r.solver, null, 1)}</pre>}
      </details>
    </section>
  )
}

export function RoundReviewScreen() {
  const runId = Number(useParams().id)
  const load = useLoad({
    queryKey: keys.roundReview(runId),
    queryFn: () => api.get('/api/round-reviews/{run_id}', { path: { run_id: runId } }),
  })
  return (
    <>
      <PageHeader
        title={load.status === 'ready' ? `Round review: ${load.data.name}` : `Round review, run #${runId}`}
        scope="Findings, then every board and clip of the reviewer's sample"
        actions={
          <div className="flex gap-2">
            <ButtonLink to={`/runs/${runId}`} variant="outline">
              Run transcript
            </ButtonLink>
            <ButtonLink to="/round-reviews" variant="outline">
              All round reviews
            </ButtonLink>
          </div>
        }
      />
      <DataView
        state={load}
        isEmpty={() => false}
        skeleton={<Skeleton className="h-60 w-full" />}
        empty={<EmptyState title="Nothing saved">No review.</EmptyState>}
      >
        {d => (
          <div className="grid gap-6">
            <MetricStrip label="Review summary">
              <Metric label="Rounds" value={format.integer(d.rounds)} />
              <Metric label="Blockers" value={format.integer(d.blocker)} />
              <Metric label="Major" value={format.integer(d.major)} />
              <Metric label="Minor" value={format.integer(d.minor)} />
            </MetricStrip>
            <p>{d.summary}</p>
            <section className="grid gap-3" aria-label="Findings">
              <h2 className="type-title-md">Findings</h2>
              {d.finding_list.length === 0 ? (
                <EmptyState title="No findings">The reviewer found nothing to report.</EmptyState>
              ) : (
                d.finding_list.map(f => <FindingCard key={`${f.round}-${f.title}`} f={f} />)
              )}
            </section>
            <details>
              <summary className="cursor-pointer type-title-sm">The kind as the reviewer was given it</summary>
              <pre className="whitespace-pre-wrap type-body-sm">{JSON.stringify(d.dossier, null, 1)}</pre>
              <pre className="whitespace-pre-wrap type-body-sm">{d.guide}</pre>
            </details>
            <section className="grid gap-4" aria-label="Rounds">
              <h2 className="type-title-md">Rounds</h2>
              {d.round_list.map(r => (
                <Round key={r.id} r={r} findings={d.finding_list.filter(f => f.round === r.id)} />
              ))}
            </section>
          </div>
        )}
      </DataView>
    </>
  )
}
