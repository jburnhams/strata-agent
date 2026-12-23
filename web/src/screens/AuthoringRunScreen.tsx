// The one question: "Which version should a person adopt, and what did each reader say of it?"
// The verdict is recorded here (or sent by Flashtap or Etch); adopting the text is not: passing `round_template` drafts save to Flashtap as immutable `draft` revisions via its API; human promotion happens on Flashtap `/kinds` (legacy `round_spec` runs used `flashtap kinds adopt`).
import { useParams } from 'react-router'
import { ButtonLink, DataView, EmptyState, format, Metric, MetricStrip, PageHeader, Skeleton, Status, useLoad } from 'strata-react'
import { api, type AuthoringRunDoc, keys } from '../api'
import { AuthoringVerdict } from './AuthoringVerdict'

type Candidate = AuthoringRunDoc['candidate_list'][number]

function Version({ c, proposed, chosen }: { c: Candidate; proposed: boolean; chosen: boolean }) {
  return (
    <section id={`v${c.version}`} className="grid gap-3 rounded-lg border border-line p-4" aria-label={`Version ${c.version}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="type-title-sm">Version {c.version}</h3>
        <span className="type-body-sm text-ink-soft">
          {c.produced_by}
          {c.parent_version !== null && `, from version ${c.parent_version}`}
        </span>
        {c.passed && <Status tone="success">passed every check</Status>}
        {proposed && <Status tone="neutral">proposed</Status>}
        {chosen && <Status tone="success">chosen</Status>}
        {c.code_problems > 0 && <Status tone="warning">{`${c.code_problems} code problem${c.code_problems === 1 ? '' : 's'}`}</Status>}
      </div>
      <div className="grid gap-2" aria-label={`Readings of version ${c.version}`}>
        {c.readings.length === 0 && <p className="type-body-sm text-ink-soft">No reader read this version.</p>}
        {c.readings.map((r, i) => (
          <div key={`${r.reader}-${i}`} className="grid gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <Status tone={r.ok ? 'success' : 'danger'}>{`${r.reader} ${r.ok ? 'passed' : 'did not pass'}`}</Status>
              {r.model && <span className="font-mono type-body-sm text-ink-soft">{r.model}</span>}
            </div>
            {r.summary && <p className="type-body-sm">{r.summary}</p>}
            {r.problems.length > 0 && (
              <ul className="list-disc pl-5 type-body-sm">
                {r.problems.map((p, n) => (
                  <li key={`${n}-${p}`}>{p}</li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
      {c.diff && (
        <details open>
          <summary className="cursor-pointer type-body-sm">What changed from version {c.parent_version}</summary>
          <pre className="whitespace-pre-wrap font-mono type-body-sm">{c.diff}</pre>
        </details>
      )}
      <details>
        <summary className="cursor-pointer type-body-sm">The whole text of version {c.version}</summary>
        <pre className="whitespace-pre-wrap font-mono type-body-sm">{c.text}</pre>
      </details>
    </section>
  )
}

export function AuthoringRunScreen() {
  const id = Number(useParams().id)
  const load = useLoad({
    queryKey: keys.authoringRun(id),
    queryFn: () => api.get('/api/authoring/{authoring_run_id}', { path: { authoring_run_id: id } }),
  })
  return (
    <>
      <PageHeader
        title={load.status === 'ready' ? `Authoring run #${id}: ${load.data.kind}` : `Authoring run #${id}`}
        scope="Every version, what each reader said, and the change between them"
        actions={
          <div className="flex gap-2">
            {load.status === 'ready' && load.data.run_id !== null && (
              <ButtonLink to={`/runs/${load.data.run_id}`} variant="outline">
                Run transcript
              </ButtonLink>
            )}
            <ButtonLink to="/authoring" variant="outline">
              All authoring runs
            </ButtonLink>
          </div>
        }
      />
      <DataView
        state={load}
        isEmpty={() => false}
        skeleton={<Skeleton className="h-60 w-full" />}
        empty={<EmptyState title="Nothing saved">No run.</EmptyState>}
      >
        {d => (
          <div className="grid gap-6">
            <MetricStrip label="Run summary">
              <Metric label="Versions" value={format.integer(d.candidates)} />
              <Metric label="Passed" value={d.passed_version === null ? 'none' : `version ${d.passed_version}`} />
              <Metric label="Ended" value={d.status} />
            </MetricStrip>
            <section className="grid gap-2" aria-label="Brief and sources">
              <h2 className="type-title-md">Brief</h2>
              <pre className="whitespace-pre-wrap font-mono type-body-sm">{JSON.stringify(d.brief, null, 1)}</pre>
              {d.source_names.length > 0 && <p className="type-body-sm">Checked against: {d.source_names.join(', ')}</p>}
              <p className="type-body-sm text-ink-soft">
                Models:{' '}
                {Object.entries(d.models)
                  .map(([k, v]) => `${k} ${v}`)
                  .join(', ')}
              </p>
            </section>
            {d.adoption && <p>Adoption: {d.adoption}</p>}
            <AuthoringVerdict key={d.id} run={d} />
            <section className="grid gap-4" aria-label="Versions">
              <h2 className="type-title-md">Versions</h2>
              {d.candidate_list.map(c => (
                <Version key={c.version} c={c} proposed={d.proposed_version === c.version} chosen={d.chosen_version === c.version} />
              ))}
            </section>
          </div>
        )}
      </DataView>
    </>
  )
}
