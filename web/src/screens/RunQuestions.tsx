// The one question: "Is this run waiting for me, and what does it need to hear?"
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import {
  AsyncButton,
  ChoiceGroup,
  DataView,
  Field,
  format,
  Skeleton,
  Status,
  Textarea,
  TextLink,
  useAsyncAction,
  useLoad,
} from 'strata-react'
import { api, type ClarifyRecord, keys } from '../api'

const SENDER_WORDS = { principal: 'can answer', participant: 'noted, cannot answer', automation: 'ignored' } as const

type Rule = ClarifyRecord['principal_set'][number]

/** A rule in the words a person would use. */
function ruleWords(rule: Rule): string {
  if (typeof rule === 'object') return 'named' in rule ? rule.named.id : `members of ${rule.team}`
  return {
    principal: 'the people allowed to direct the bot',
    requested_by: 'whoever requested the run',
    trigger_owner: 'whoever requested the run',
    pr_author: 'the pull request author',
    issue_reporter: 'the issue reporter',
    issue_assignee: 'the issue assignees',
  }[rule]
}

/** What a reply did, so a late one is not mistaken for an answer. */
function replyWords(r: ClarifyRecord['replies'][number], closed: boolean): string {
  if (r.channel === 'ui') return 'answered on the run page'
  if (r.sender === 'principal' && !r.acted_on && closed) return 'came after the question closed, resumed nothing'
  return SENDER_WORDS[r.sender]
}

/** What was said where the question was also posted, and who of them counts. */
function ChannelReplies({ gate }: { gate: ClarifyRecord }) {
  if (!gate.channel) return null
  return (
    <div className="grid gap-1">
      <p className="type-body-sm text-muted-foreground">
        Also posted on {gate.channel}. A reply there answers it here from {gate.principal_set.map(ruleWords).join(', ')}.
        {gate.mirrored && ' How it ended is recorded there too.'}
      </p>
      {gate.replies.length > 0 && (
        <ul aria-label="Replies on the channel" className="grid gap-1">
          {gate.replies.map(r => (
            <li key={r.id} className="type-body-sm">
              <strong>{r.author}</strong> ({replyWords(r, gate.state !== 'open')}): {r.text}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** What a yes would let the run do: named first, so nobody approves something unnamed. */
function ActionSummary({ action }: { action: NonNullable<ClarifyRecord['action']> }) {
  return (
    <div className="grid gap-1 rounded-control bg-muted p-3">
      <p className="type-body">
        <strong>{action.operation}</strong> on <strong>{action.target}</strong>
      </p>
      <p className="type-body-sm whitespace-pre-wrap text-muted-foreground">{action.steps}</p>
      {action.staged_paths.length > 0 && <p className="type-body-sm text-muted-foreground">Files: {action.staged_paths.join(', ')}</p>}
    </div>
  )
}

function OpenQuestion({ gate, runId }: { gate: ClarifyRecord; runId: number }) {
  const queryClient = useQueryClient()
  const [option, setOption] = useState('')
  const [text, setText] = useState('')
  const send = useAsyncAction(
    async () => {
      try {
        await api.post('/api/questions/{gate_id}/replies', {
          path: { gate_id: gate.id },
          json: { bound_digest: gate.bound_digest, option_id: option || null, text: text.trim() || null },
        })
      } finally {
        // The run moved on (or the question closed), so every read of it is stale whichever way this went.
        await queryClient.invalidateQueries({ queryKey: keys.run(runId) })
        await queryClient.invalidateQueries({ queryKey: keys.runQuestions(runId) })
        await queryClient.invalidateQueries({ queryKey: keys.runEvents(runId) })
        await queryClient.invalidateQueries({ queryKey: keys.runs })
      }
    },
    { validate: () => ({ answer: option || text.trim() ? undefined : 'Choose an option or write an answer.' }) },
  )
  return (
    <form
      aria-label="Answer the run's question"
      noValidate
      className="grid max-w-2xl gap-4 rounded-surface border border-border p-4"
      onSubmit={e => {
        e.preventDefault()
        void send.run()
      }}
    >
      <div className="grid gap-1">
        <p className="type-body font-medium">{gate.question}</p>
        {gate.context && <p className="type-body-sm text-muted-foreground">{gate.context}</p>}
      </div>
      {gate.action && <ActionSummary action={gate.action} />}
      <ChannelReplies gate={gate} />
      {gate.options.length > 0 && (
        <ChoiceGroup
          legend="Options"
          name={`question-${gate.id}`}
          choices={gate.options.map(o => ({ value: o.id, label: o.label }))}
          value={option}
          onChange={setOption}
          error={send.fieldErrors.answer}
        />
      )}
      <Field
        label={gate.options.length > 0 ? 'Add a note (optional)' : 'Your answer'}
        error={gate.options.length > 0 ? undefined : send.fieldErrors.answer}
        hint={`The run waits until ${format.dateTime(gate.expires)}, then stops.`}
      >
        <Textarea
          rows={3}
          value={text}
          onChange={e => {
            setText(e.target.value)
            send.clearFieldError('answer')
          }}
        />
      </Field>
      <div className="flex flex-wrap items-center gap-3">
        <AsyncButton
          type="submit"
          variant="default"
          phase={send.phase}
          error={send.error}
          labels={
            gate.kind === 'approve_action'
              ? { idle: 'Send reply', pending: 'Sending…', done: 'Sent' }
              : { idle: 'Send answer', pending: 'Sending…', done: 'Sent' }
          }
        />
        {/* The button announces the refusal to a screen reader only; the sentence is shown here for everyone. */}
        {send.phase === 'error' && <p className="type-body-sm text-danger">{send.error}</p>}
      </div>
    </form>
  )
}

function Answered({ gate }: { gate: ClarifyRecord }) {
  const chosen = gate.options.find(o => o.id === gate.option_id)?.label
  const answer = [chosen, gate.answer].filter(Boolean).join('. ')
  return (
    <li className="grid gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="type-body font-medium">{gate.question}</span>
        <Status tone={gate.state === 'resolved' ? 'success' : 'neutral'}>{gate.state === 'resolved' ? 'Answered' : 'Expired'}</Status>
      </div>
      {gate.state === 'resolved' && (
        <span className="type-body-sm text-muted-foreground">
          {answer}
          {gate.replied_by && gate.replied_by !== 'owner' ? ` (${gate.replied_by})` : ''}
        </span>
      )}
      <ChannelReplies gate={gate} />
      {gate.execute_run_id !== null && (
        <span className="type-body-sm">
          Approved: <TextLink to={`/runs/${gate.execute_run_id}`}>run #{gate.execute_run_id} was started to take the action</TextLink>
        </span>
      )}
    </li>
  )
}

/** What the run asked a person. Most runs ask nothing, so the section is absent until there is a question. */
export function RunQuestions({ runId }: { runId: number }) {
  const load = useLoad({
    queryKey: keys.runQuestions(runId),
    queryFn: () => api.get('/api/runs/{run_id}/questions', { path: { run_id: runId } }),
  })
  const queryClient = useQueryClient()
  // Reading the questions closes a gate that ran out, and that ends the run: the header and the events read earlier are
  // stale. Not the questions themselves: invalidating those would read them again.
  const hasExpired = load.status === 'ready' && load.data.some(g => g.state === 'expired')
  useEffect(() => {
    if (!hasExpired) return
    void queryClient.invalidateQueries({ queryKey: keys.run(runId), exact: true })
    void queryClient.invalidateQueries({ queryKey: keys.runEvents(runId) })
  }, [hasExpired, queryClient, runId])
  if (load.status === 'ready' && load.data.length === 0) return null
  return (
    <section aria-labelledby="questions-heading" className="grid gap-3">
      <h2 id="questions-heading" className="type-heading">
        Questions
      </h2>
      <DataView state={load} isEmpty={rows => rows.length === 0} skeleton={<Skeleton className="h-32 w-full" />} empty={null}>
        {gates => {
          const open = gates.find(g => g.state === 'open')
          const closed = gates.filter(g => g.state !== 'open')
          return (
            <div className="grid gap-4">
              {open && <OpenQuestion key={open.id} gate={open} runId={runId} />}
              {closed.length > 0 && (
                <ul aria-label="Earlier questions" className="grid gap-3">
                  {closed.map(g => (
                    <Answered key={g.id} gate={g} />
                  ))}
                </ul>
              )}
            </div>
          )
        }}
      </DataView>
    </section>
  )
}
