// The one question: "What did the reviewer find and miss in this benchmark run?"
import { useLocation, useParams } from 'react-router'
import {
  ButtonLink,
  type Column,
  DataTable,
  DataView,
  EmptyState,
  format,
  Metric,
  MetricStrip,
  PageHeader,
  Status,
  TableSkeleton,
  TextLink,
  useLoad,
  useSearchParam,
} from 'strata-react'
import { api, type BenchFinding, type BenchGolden, type BenchGroup, type BenchPrResult, type BenchRunDetail, keys } from '../api'

const verdicts: Record<BenchFinding['status'], { label: string; tone: 'success' | 'danger' }> = {
  matched_tp: { label: 'known issue', tone: 'success' },
  novel_tp: { label: 'new and real', tone: 'success' },
  matched_fp: { label: 'known false alarm', tone: 'danger' },
  novel_fp: { label: 'false alarm', tone: 'danger' },
}

const placed = (f: { file: string; start_line: number; end_line: number; message: string }) => (
  <div className="grid gap-1">
    <span className="font-mono type-body-sm text-ink-soft break-all">
      {f.file}:{f.start_line}
      {f.end_line !== f.start_line && `–${f.end_line}`}
    </span>
    <span>{f.message}</span>
  </div>
)

const findingColumns: Column<BenchFinding>[] = [
  {
    key: 'status',
    header: 'Verdict',
    value: f => f.status,
    cell: f => <Status tone={verdicts[f.status].tone}>{verdicts[f.status].label}</Status>,
  },
  { key: 'severity', header: 'Severity', value: f => f.severity },
  { key: 'message', header: 'Finding', value: f => f.file, cell: f => placed(f) },
]

const goldenColumns: Column<BenchGolden>[] = [
  {
    key: 'found',
    header: 'Result',
    value: g => (g.found ? 1 : 0),
    cell: g => <Status tone={g.found ? 'success' : 'warning'}>{g.found ? 'found' : 'missed'}</Status>,
  },
  { key: 'severity', header: 'Severity', value: g => g.severity },
  { key: 'message', header: 'Known issue', value: g => g.file, cell: g => placed(g) },
]

function groupColumns(header: string): Column<BenchGroup>[] {
  return [
    { key: 'name', header, value: g => g.name },
    {
      key: 'known',
      header: 'Known',
      numeric: true,
      value: g => g.scores.golden_tp_count,
      cell: g => format.integer(g.scores.golden_tp_count),
    },
    {
      key: 'raised',
      header: 'Raised',
      numeric: true,
      value: g => g.scores.candidate_count,
      cell: g => format.integer(g.scores.candidate_count),
    },
    {
      key: 'precision',
      header: 'Precision',
      numeric: true,
      value: g => g.scores.grounded_precision,
      cell: g => format.percent(g.scores.grounded_precision),
    },
    {
      key: 'recall',
      header: 'Recall',
      numeric: true,
      value: g => g.scores.grounded_recall,
      cell: g => format.percent(g.scores.grounded_recall),
    },
  ]
}

function Run({ detail }: { detail: BenchRunDetail }) {
  const { run, prs } = detail
  const [picked] = useSearchParam<string>('pr', { default: '' })
  const { search } = useLocation()
  // Choosing a pull request keeps every other URL state (the tables' sorts).
  const prLink = (key: string) => {
    const next = new URLSearchParams(search)
    next.set('pr', key)
    return `?${next.toString()}`
  }
  const pr = prs.find(p => p.pr_key === picked) ?? prs[0]

  const prColumns: Column<BenchPrResult>[] = [
    {
      key: 'pr',
      header: 'Pull request',
      value: p => p.pr_key,
      cell: p => <TextLink to={prLink(p.pr_key)}>{p.pr_key}</TextLink>,
    },
    {
      key: 'raised',
      header: 'Raised',
      numeric: true,
      value: p => p.scores.candidate_count,
      cell: p => format.integer(p.scores.candidate_count),
    },
    {
      key: 'known',
      header: 'Known',
      numeric: true,
      value: p => p.scores.golden_tp_count,
      cell: p => format.integer(p.scores.golden_tp_count),
    },
    {
      key: 'precision',
      header: 'Precision',
      numeric: true,
      value: p => p.scores.grounded_precision,
      cell: p => format.percent(p.scores.grounded_precision),
    },
    {
      key: 'recall',
      header: 'Recall',
      numeric: true,
      value: p => p.scores.grounded_recall,
      cell: p => format.percent(p.scores.grounded_recall),
    },
  ]

  return (
    <div className="grid gap-8">
      <MetricStrip label="Scores, averaged per PR">
        <Metric label="Precision" value={format.percent(run.scores.grounded_precision)} note="against known issues" />
        <Metric label="Recall" value={format.percent(run.scores.grounded_recall)} note="against known issues" />
        <Metric label="Aug. precision" value={format.percent(run.scores.augmented_precision)} note="counting new real ones" />
        <Metric label="Aug. recall" value={format.percent(run.scores.augmented_recall)} note="counting new real ones" />
        <Metric label="Review cost" value={format.currency(run.reviewer_cost_usd, { decimals: 3 })} />
        <Metric label="Judge cost" value={format.currency(run.judge_cost_usd, { decimals: 4 })} />
      </MetricStrip>

      <p className="type-body-sm text-ink-soft">
        {run.reviewer_model || run.agent} reviewed, {run.judge_model} judged, {format.dateTime(run.judged)}. PRs:{' '}
        {format.integer(run.pr_count)} (set {run.prs_hash.slice(0, 8)}, golden {run.golden_hash.slice(0, 8)}).{run.note && ` ${run.note}`}
      </p>

      <section aria-labelledby="severity-heading" className="grid gap-3">
        <h2 id="severity-heading" className="type-heading">
          By severity and category
        </h2>
        <DataTable
          caption="Scores by severity"
          rows={detail.by_severity}
          rowKey={g => g.name}
          columns={groupColumns('Severity')}
          sortParam="sev"
        />
        <DataTable
          caption="Scores by category"
          rows={detail.by_category}
          rowKey={g => g.name}
          columns={groupColumns('Category')}
          sortParam="cat"
        />
      </section>

      <section aria-labelledby="prs-heading" className="grid gap-3">
        <h2 id="prs-heading" className="type-heading">
          Pull requests
        </h2>
        <DataTable caption="Scores by pull request" rows={prs} rowKey={p => p.pr_key} columns={prColumns} sortParam="sort" />
      </section>

      {pr && (
        <section aria-labelledby="pr-heading" className="grid gap-3">
          <h2 id="pr-heading" className="type-heading break-all">
            {pr.pr_key}
          </h2>
          {pr.findings.length === 0 ? (
            <EmptyState title="No findings">The reviewer raised nothing on this pull request.</EmptyState>
          ) : (
            <DataTable
              caption="What the reviewer raised"
              rows={pr.findings}
              rowKey={f => `${f.file}:${f.start_line}:${f.message}`}
              columns={findingColumns}
              sortParam="found"
            />
          )}
          {pr.golden.length === 0 ? (
            <p className="type-body-sm text-ink-soft">
              No known issues are stored for this pull request (bench-import --golden stores them).
            </p>
          ) : (
            <DataTable
              caption="Known issues in this pull request"
              rows={pr.golden}
              rowKey={g => `${g.file}:${g.start_line}:${g.message}`}
              columns={goldenColumns}
              sortParam="known"
            />
          )}
        </section>
      )}
    </div>
  )
}

export function BenchDetailScreen() {
  const runId = Number(useParams().id)
  const load = useLoad({
    queryKey: keys.benchRun(runId),
    queryFn: () => api.get('/api/bench/runs/{run_id}', { path: { run_id: runId } }),
  })
  return (
    <>
      <PageHeader
        title={load.status === 'ready' ? load.data.run.name : `Benchmark run ${runId}`}
        scope="ReviewBench scores and findings"
        actions={
          <ButtonLink to="/bench" variant="outline">
            All runs
          </ButtonLink>
        }
      />
      <DataView state={load} isEmpty={() => false} skeleton={<TableSkeleton rows={6} columns={5} />} empty={null}>
        {detail => <Run detail={detail} />}
      </DataView>
    </>
  )
}
