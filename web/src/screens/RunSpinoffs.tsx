// The one question: "What did this run say was out of its scope, and is any of it waiting for me to say go?"
import { useQueryClient } from '@tanstack/react-query'
import { AsyncButton, DataView, format, Skeleton, Status, TextLink, useAsyncAction, useLoad } from 'strata-react'
import { api, keys, statusTone, type SpinoffRecord } from '../api'

const RELATION_WORDS = {
  blocks_this: 'It could not finish without this',
  follows_this: 'It finished its own part, and this also needs doing',
  unknown: 'It proposed work that could not be read',
} as const

// Why a proposal was not started, in words. The run proposed it; a rule of the template stopped it.
const DECLINED_WORDS: Record<string, string> = {
  depth: 'Not started: work that was itself spun off may not spin off more.',
  subject_cap: 'Not started: this subject already has as much open work as the template allows.',
  per_run_cap: 'Not started: more proposals than one run may make.',
  relation_not_offered: 'Not started: the template does not offer this kind of proposal.',
  status_not_on_edge: 'Not started: the run did not end the way this kind of proposal starts on.',
  needs_pipeline_run: 'Not started: nothing here can wait for it.',
}

/** The approval a person answers: the proposal is named first, so nobody starts work they have not read. */
function Approval({ proposal, runId }: { proposal: SpinoffRecord; runId: number }) {
  const queryClient = useQueryClient()
  const submit = (decision: 'approve' | 'reject') => async () => {
    try {
      await api.post('/api/gates/{gate_id}/replies', {
        path: { gate_id: proposal.gate_ref as string },
        json: { option_id: decision, bound_digest: `sha256:${proposal.bound_digest}` },
      })
    } finally {
      // The child started or was dropped, and a parent waiting on it may have moved: every read of both is stale.
      await queryClient.invalidateQueries({ queryKey: keys.runSpinoffs(runId) })
      await queryClient.invalidateQueries({ queryKey: keys.run(runId) })
      await queryClient.invalidateQueries({ queryKey: keys.runs })
    }
  }
  const approve = useAsyncAction(submit('approve'))
  const reject = useAsyncAction(submit('reject'))
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label={`Approval for ${proposal.title}`}>
      <span className="type-body-sm text-muted-foreground">
        Starts only if you approve, until {format.dateTime(proposal.expires as string)}.
      </span>
      {/* Outline, not filled: several proposals can wait at once, and a view has one filled button at most. */}
      <AsyncButton
        variant="outline"
        phase={approve.phase}
        error={approve.error}
        disabled={reject.phase === 'pending'}
        labels={{ idle: 'Start this work', pending: 'Starting…', done: 'Started' }}
        onClick={() => void approve.run()}
      />
      <AsyncButton
        variant="outline"
        phase={reject.phase}
        error={reject.error}
        disabled={approve.phase === 'pending'}
        labels={{ idle: 'Do not start', pending: 'Dropping…', done: 'Dropped' }}
        onClick={() => void reject.run()}
      />
      {approve.phase === 'error' && <p className="type-body-sm text-danger">{approve.error}</p>}
      {reject.phase === 'error' && <p className="type-body-sm text-danger">{reject.error}</p>}
    </div>
  )
}

/** Where a proposal stands, as a person would say it. */
function Standing({ proposal }: { proposal: SpinoffRecord }) {
  if (proposal.state === 'declined') {
    return <span className="type-body-sm text-muted-foreground">{DECLINED_WORDS[proposal.reason ?? ''] ?? 'Not started.'}</span>
  }
  if (proposal.gate_state === 'resolved' && proposal.decision === 'reject') {
    return <span className="type-body-sm text-muted-foreground">You chose not to start it.</span>
  }
  if (proposal.gate_state === 'expired')
    return <span className="type-body-sm text-muted-foreground">Nobody answered in time, so it was dropped.</span>
  if (proposal.gate_state === 'cancelled')
    return <span className="type-body-sm text-muted-foreground">The approval was cancelled, so it was dropped.</span>
  if (proposal.child_run_id !== null) {
    return (
      <span className="type-body-sm">
        <TextLink to={`/runs/${proposal.child_run_id}`}>Run #{proposal.child_run_id}</TextLink> is {proposal.child_status}.
      </span>
    )
  }
  return null
}

function Proposal({ proposal, runId }: { proposal: SpinoffRecord; runId: number }) {
  // A proposal that started has its child's status; one a rule stopped has no child.
  const status = proposal.child_status ?? 'declined'
  // An abandoned child never started (declined, lapsed or cancelled), which the line beneath says in words.
  const standing = proposal.state === 'declined' || status === 'abandoned' ? 'Not started' : status
  return (
    <li className="grid gap-2 rounded-surface border border-border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="type-body font-medium">{proposal.title}</span>
        <Status tone={standing === 'Not started' ? 'neutral' : status === 'waiting' ? 'warning' : statusTone(status)}>
          {proposal.gate_state === 'open' ? 'Waiting for you' : standing}
        </Status>
      </div>
      <p className="type-body-sm text-muted-foreground">{RELATION_WORDS[proposal.relation]}.</p>
      <p className="type-body-sm whitespace-pre-wrap">{proposal.rationale}</p>
      {proposal.paths.length > 0 && <p className="type-body-sm text-muted-foreground">Where: {proposal.paths.join(', ')}</p>}
      <Standing proposal={proposal} />
      {proposal.gate_state === 'open' && <Approval proposal={proposal} runId={runId} />}
    </li>
  )
}

/** The work a run proposed instead of doing. Most runs propose nothing, so the section is absent until one does. */
export function RunSpinoffs({ runId }: { runId: number }) {
  const load = useLoad({
    queryKey: keys.runSpinoffs(runId),
    queryFn: () => api.get('/api/runs/{run_id}/spinoffs', { path: { run_id: runId } }),
  })
  if (load.status === 'ready' && load.data.length === 0) return null
  return (
    <section aria-labelledby="spinoffs-heading" className="grid gap-3">
      <h2 id="spinoffs-heading" className="type-heading">
        Proposed work
      </h2>
      <DataView state={load} isEmpty={rows => rows.length === 0} skeleton={<Skeleton className="h-24 w-full" />} empty={null}>
        {proposals => (
          <ul aria-label="Proposed work" className="grid max-w-2xl gap-3">
            {proposals.map(p => (
              <Proposal key={p.id} proposal={p} runId={runId} />
            ))}
          </ul>
        )}
      </DataView>
    </section>
  )
}
