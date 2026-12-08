// The one question: "How good is the reviewer on ReviewBench, and is it getting better?"
import { type Column, DataTable, DataView, EmptyState, format, PageHeader, TableSkeleton, TextLink, useLoad } from 'strata-react'
import { api, type BenchRunSummary, keys } from '../api'

const ratio = (
  key: 'grounded_precision' | 'grounded_recall' | 'augmented_precision' | 'augmented_recall',
  header: string,
): Column<BenchRunSummary> => ({
  key,
  header,
  numeric: true,
  value: r => r.scores[key],
  cell: r => format.percent(r.scores[key]),
})

const columns: Column<BenchRunSummary>[] = [
  { key: 'name', header: 'Run', value: r => r.name, cell: r => <TextLink to={`/bench/${r.id}`}>{r.name}</TextLink> },
  {
    key: 'models',
    header: 'Reviewer and judge',
    value: r => r.reviewer_model,
    cell: r => (
      <div className="grid gap-1 font-mono type-body-sm">
        <span>{r.reviewer_model || r.agent || '–'}</span>
        <span className="text-ink-soft">judge {r.judge_model}</span>
      </div>
    ),
  },
  { key: 'prs', header: 'PRs', numeric: true, value: r => r.pr_count, cell: r => format.integer(r.pr_count) },
  ratio('grounded_precision', 'Precision'),
  ratio('grounded_recall', 'Recall'),
  ratio('augmented_precision', 'Aug. precision'),
  ratio('augmented_recall', 'Aug. recall'),
  {
    key: 'cost',
    header: 'Review cost',
    numeric: true,
    value: r => r.reviewer_cost_usd,
    cell: r => format.currency(r.reviewer_cost_usd, { decimals: 3 }),
  },
  { key: 'judged', header: 'Judged', value: r => r.judged, cell: r => format.dateTime(r.judged) },
]

export function BenchScreen() {
  const load = useLoad({ queryKey: keys.bench, queryFn: () => api.get('/api/bench/runs') })
  return (
    <>
      <PageHeader title="Benchmark" scope="ReviewBench scores, averaged per PR. Compare runs that share a judge and a set of PRs" />
      <DataView
        state={load}
        isEmpty={rows => rows.length === 0}
        skeleton={<TableSkeleton rows={4} columns={7} />}
        empty={<EmptyState title="No benchmark runs">Import a judged run with strata-agent review bench-import.</EmptyState>}
      >
        {rows => <DataTable caption="ReviewBench runs" rows={rows} rowKey={r => String(r.id)} columns={columns} sortParam="sort" />}
      </DataView>
    </>
  )
}
