// The one question: "What did the round reviewer find in each Flashtap kind it reviewed?"
import { type Column, DataTable, DataView, EmptyState, format, PageHeader, Status, TableSkeleton, TextLink, useLoad } from 'strata-react'
import { api, keys, type RoundReviewRow } from '../api'

const columns: Column<RoundReviewRow>[] = [
  {
    key: 'kind',
    header: 'Kind',
    value: r => r.name,
    cell: r => (
      <TextLink to={`/round-reviews/${r.run_id}`}>
        {r.name} <span className="font-mono type-body-sm text-ink-soft">{r.kind}</span>
      </TextLink>
    ),
  },
  { key: 'rounds', header: 'Rounds', value: r => r.rounds, cell: r => format.integer(r.rounds) },
  {
    key: 'findings',
    header: 'Findings',
    value: r => r.blocker * 10000 + r.major * 100 + r.minor,
    cell: r =>
      r.findings === 0 ? (
        <Status tone="success">none</Status>
      ) : (
        <span className="flex flex-wrap gap-1">
          {r.blocker > 0 && <Status tone="danger">{`${r.blocker} blocker`}</Status>}
          {r.major > 0 && <Status tone="warning">{`${r.major} major`}</Status>}
          {r.minor > 0 && <Status tone="neutral">{`${r.minor} minor`}</Status>}
          {(r.nit ?? 0) > 0 && <Status tone="neutral">{`${r.nit} nit`}</Status>}
        </span>
      ),
  },
  { key: 'summary', header: 'Summary', value: r => r.summary, cell: r => <span className="line-clamp-2">{r.summary}</span> },
  { key: 'model', header: 'Reviewer', value: r => r.model, cell: r => <span className="font-mono type-body-sm">{r.model}</span> },
  { key: 'run', header: 'Run', value: r => r.run_id, cell: r => <TextLink to={`/runs/${r.run_id}`}>#{r.run_id}</TextLink> },
  { key: 'created', header: 'Reviewed', value: r => r.created, cell: r => format.dateTime(r.created) },
]

export function RoundReviewsScreen() {
  const load = useLoad({ queryKey: keys.roundReviews, queryFn: () => api.get('/api/round-reviews') })
  return (
    <>
      <PageHeader
        title="Round reviews"
        scope="Reviews of Flashtap kinds of round: findings, and every board and clip the reviewer saw and heard"
      />
      <DataView
        state={load}
        isEmpty={rows => rows.length === 0}
        skeleton={<TableSkeleton rows={4} columns={7} />}
        empty={
          <EmptyState title="No round reviews yet">
            Run <span className="font-mono">strata-agent round-review &lt;kit&gt;</span> on a kit made by{' '}
            <span className="font-mono">flashtap kinds kit</span>; the review and its kit are kept here.
          </EmptyState>
        }
      >
        {rows => <DataTable caption="Round reviews" rows={rows} rowKey={r => String(r.run_id)} columns={columns} sortParam="sort" />}
      </DataView>
    </>
  )
}
