// The one question: "What did the authoring agent make, and did each reader pass it?"
import { type Column, DataTable, DataView, EmptyState, format, PageHeader, Status, TableSkeleton, TextLink, useLoad } from 'strata-react'
import { api, type AuthoringRunRow, keys } from '../api'
import { REASON_WORDS, VERDICT_WORDS } from './AuthoringVerdict'

const columns: Column<AuthoringRunRow>[] = [
  {
    key: 'run',
    header: 'Authoring run',
    value: r => r.id,
    cell: r => (
      <TextLink to={`/authoring/${r.id}`}>
        #{r.id} <span className="font-mono type-body-sm text-ink-soft">{r.kind}</span>
      </TextLink>
    ),
  },
  {
    key: 'result',
    header: 'Result',
    value: r => (r.passed_version === null ? 0 : 1),
    cell: r =>
      r.passed_version === null ? (
        <Status tone="warning">no version passed</Status>
      ) : (
        <Status tone="success">{`version ${r.passed_version} passed`}</Status>
      ),
  },
  {
    key: 'verdict',
    header: 'Your verdict',
    value: r => r.verdict,
    missing: 'not judged',
    cell: r =>
      r.verdict && (
        <span className="grid gap-1">
          <Status tone={VERDICT_WORDS[r.verdict].tone}>{VERDICT_WORDS[r.verdict].word}</Status>
          {r.verdict_reason && <span className="type-body-sm text-ink-soft">{REASON_WORDS[r.verdict_reason]}</span>}
        </span>
      ),
  },
  { key: 'candidates', header: 'Versions', value: r => r.candidates, cell: r => format.integer(r.candidates) },
  { key: 'status', header: 'Ended', value: r => r.status, cell: r => r.status },
  {
    key: 'why',
    header: 'Why',
    value: r => r.ending_reason,
    cell: r =>
      r.ending_reason && (
        <span className="grid">
          <span>{ENDING_WORDS[r.ending_reason]}</span>
          <span className="type-body-sm text-ink-soft">{`${r.ending_reason_by}'s word`}</span>
        </span>
      ),
  },
  {
    key: 'models',
    header: 'Models',
    value: r => Object.values(r.models).join(' '),
    cell: r => <span className="font-mono type-body-sm">{[...new Set(Object.values(r.models))].join(', ')}</span>,
  },
  {
    key: 'agent',
    header: 'Run',
    value: r => r.run_id ?? 0,
    cell: r => (r.run_id === null ? '' : <TextLink to={`/runs/${r.run_id}`}>#{r.run_id}</TextLink>),
  },
  { key: 'created', header: 'Started', value: r => r.created, cell: r => format.dateTime(r.created) },
]

const ENDING_WORDS: Record<NonNullable<AuthoringRunRow['ending_reason']>, string> = {
  source_fault: 'A source is wrong',
  wanted: 'Something is missing',
  readers_disagree: 'Readers disagree',
  check_could_not_run: 'A check could not run',
  limit: 'Hit a limit',
  harness_fault: 'Harness fault',
  stopped_by_person: 'Stopped by a person',
}

/** How many runs ended for each reason, most first: which fault to fix next. */
function endingCounts(rows: AuthoringRunRow[]): string {
  const counts = new Map<keyof typeof ENDING_WORDS, number>()
  for (const { ending_reason: why } of rows) if (why) counts.set(why, (counts.get(why) ?? 0) + 1)
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .map(([why, n]) => `${ENDING_WORDS[why]}: ${format.integer(n)}`)
    .join(' · ')
}

export function AuthoringScreen() {
  const load = useLoad({ queryKey: keys.authoring, queryFn: () => api.get('/api/authoring') })
  return (
    <>
      <PageHeader
        title="Authoring"
        scope="Runs of the authoring agent: every version it wrote, what each reader said, and what changed between versions"
      />
      <DataView
        state={load}
        isEmpty={rows => rows.length === 0}
        skeleton={<TableSkeleton rows={4} columns={9} />}
        empty={
          <EmptyState title="No authoring runs yet">
            Run <span className="font-mono">strata-agent author &lt;kind&gt; &lt;brief.json&gt;</span>; every version it writes is kept
            here.
          </EmptyState>
        }
      >
        {rows => (
          <div className="grid gap-3">
            {endingCounts(rows) && <p className="type-body-sm text-ink-soft">{`Ended without a result. ${endingCounts(rows)}`}</p>}
            <DataTable caption="Authoring runs" rows={rows} rowKey={r => String(r.id)} columns={columns} sortParam="sort" />
          </div>
        )}
      </DataView>
    </>
  )
}
