// The one question: "Was this good enough to use, and if not, why?"
// A quick reason from a short list, so verdicts can be counted; the person's own words are optional.
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { AsyncButton, ChoiceGroup, Field, format, NativeSelect, Status, Textarea, useAsyncAction } from 'strata-react'
import { api, type AuthoringRunDoc, type AuthoringVerdictOut, keys } from '../api'

type Verdict = AuthoringVerdictOut['verdict']
type Reason = AuthoringVerdictOut['reason']

export const VERDICT_WORDS: Record<Verdict, { word: string; tone: 'success' | 'warning' | 'danger' }> = {
  approved: { word: 'approved', tone: 'success' },
  edited: { word: 'used after an edit', tone: 'warning' },
  rejected: { word: 'rejected', tone: 'danger' },
}

export const REASON_WORDS: Record<Reason, string> = {
  '': 'No reason',
  incorrect: 'Something is wrong',
  unclear: 'Unclear or confusing',
  too_hard: 'Too hard',
  too_easy: 'Too easy',
  looks_wrong: 'Looks wrong',
  off_brief: 'Not what was asked for',
  not_needed: 'Not needed',
  other: 'Something else',
}

// Not crypto.randomUUID: a browser has it only on https or localhost, and the app may be opened by address on a home network.
const newRequestId = () => Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, '0')).join('')

const VERDICTS = [
  { value: 'approved', label: 'Approve', detail: 'Used as it is' },
  { value: 'edited', label: 'Edit', detail: 'Used after I changed it' },
  { value: 'rejected', label: 'Reject', detail: 'Not used' },
]

function Given({ v }: { v: AuthoringVerdictOut }) {
  const { word, tone } = VERDICT_WORDS[v.verdict]
  return (
    <li className="grid gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <Status tone={tone}>{word}</Status>
        <span className="type-body-sm text-ink-soft">
          version {v.version}
          {v.reason && `, ${REASON_WORDS[v.reason].toLowerCase()}`}, {format.dateTime(v.created)}
          {v.source !== 'app' && `, from ${v.source === 'etch' ? 'Etch' : 'Flashtap'}`}
        </span>
      </div>
      {v.note && <p className="type-body-sm">{v.note}</p>}
      {v.diff && (
        <pre aria-label="What the edit changed" className="whitespace-pre-wrap font-mono type-body-sm">
          {v.diff}
        </pre>
      )}
    </li>
  )
}

export function AuthoringVerdict({ run }: { run: AuthoringRunDoc }) {
  // The form starts on a version, so it waits for one: a running run has none until its first is saved.
  return run.candidate_list.length > 0 ? <VerdictForm run={run} /> : null
}

function VerdictForm({ run }: { run: AuthoringRunDoc }) {
  const queryClient = useQueryClient()
  const versions = run.candidate_list.map(c => c.version)
  const [verdict, setVerdict] = useState('')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [version, setVersion] = useState(String(run.proposed_version ?? versions.at(-1)))
  const sent = useRef({ said: '', id: '' })
  const save = useAsyncAction(
    async () => {
      const json = {
        verdict: verdict as Verdict,
        reason: reason as Reason,
        note,
        version: Number(version),
        final_text: '',
        source: 'app' as const,
      }
      // One id per decision: trying the same one again after a lost answer is a retry, anything changed is a new decision.
      const said = JSON.stringify(json)
      if (sent.current.said !== said) sent.current = { said, id: newRequestId() }
      await api.post('/api/authoring/{authoring_run_id}/verdicts', {
        path: { authoring_run_id: run.id },
        json: { ...json, request_id: sent.current.id },
      })
      sent.current = { said: '', id: '' }
      await queryClient.invalidateQueries({ queryKey: keys.authoring })
    },
    {
      validate: () => ({
        verdict: verdict ? undefined : 'Choose approve, edit or reject.',
        reason: reason || !verdict || verdict === 'approved' ? undefined : 'Choose the closest reason.',
      }),
    },
  )
  return (
    <section className="grid gap-3" aria-label="Your verdict">
      <h2 className="type-title-md">Your verdict</h2>
      {run.verdicts.length > 0 && (
        <ul aria-label="Verdicts given" className="grid gap-3">
          {run.verdicts.map(v => (
            <Given key={v.id} v={v} />
          ))}
        </ul>
      )}
      <form
        aria-label="Give a verdict"
        noValidate
        className="grid max-w-2xl gap-4 rounded-surface border border-border p-4"
        onSubmit={e => {
          e.preventDefault()
          void save.run()
        }}
      >
        <ChoiceGroup
          legend={run.verdicts.length > 0 ? 'Change the verdict' : 'Was it good enough to use?'}
          name="verdict"
          choices={VERDICTS}
          value={verdict}
          onChange={v => {
            setVerdict(v)
            if (v === 'approved') setReason('') // a reason picked for a rejection is not one for approving
            save.clearFieldError('verdict')
          }}
          error={save.fieldErrors.verdict}
        />
        {verdict && (
          <>
            {versions.length > 1 && (
              <Field label="Version">
                <NativeSelect value={version} onChange={e => setVersion(e.target.value)}>
                  {versions.map(n => (
                    <option key={n} value={n}>
                      {n === run.proposed_version ? `Version ${n} (proposed)` : `Version ${n}`}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            <Field label={verdict === 'approved' ? 'Reason (optional)' : 'Reason'} error={save.fieldErrors.reason}>
              <NativeSelect
                value={reason}
                onChange={e => {
                  setReason(e.target.value)
                  save.clearFieldError('reason')
                }}
              >
                {Object.entries(REASON_WORDS).map(([k, words]) => (
                  <option key={k} value={k}>
                    {k || verdict === 'approved' ? words : 'Choose a reason'}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="In your words (optional)">
              <Textarea rows={3} maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
            </Field>
          </>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <AsyncButton
            type="submit"
            variant="default"
            phase={save.phase}
            error={save.error}
            labels={{ idle: 'Save verdict', pending: 'Saving…', done: 'Saved' }}
          />
          {save.phase === 'error' && <p className="type-body-sm text-danger">{save.error}</p>}
        </div>
      </form>
    </section>
  )
}
