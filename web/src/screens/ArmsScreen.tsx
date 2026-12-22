// The one question: "Which review configuration is working best on real pull requests: time, cost, findings, failures?"
// One row per arm (the model asked for, the model that served it, the tool options drawn), from the review store. A row links to the Reviews
// page filtered to that arm, so the numbers can be checked against the reviews behind them.
import {
  type Column,
  DataTable,
  DataView,
  EmptyState,
  FilterBar,
  format,
  PageHeader,
  TableSkeleton,
  TextLink,
  useLoad,
  useSearchParam,
} from 'strata-react'
import { api, type ArmRow, keys } from '../api'

/** The Reviews page filtered to one arm (and, with `status`, to its failures). `since` keeps the arm's window. */
export function armLink(r: ArmRow, since: string, status = ''): string {
  const q = new URLSearchParams({ model: r.model, served_by: r.served_by })
  if (r.tools) q.set('tools', r.tools)
  if (r.size) q.set('size', r.size)
  if (since) q.set('since', since)
  if (status) q.set('status', status)
  return `/reviews?${q.toString()}`
}

const dash = (v: number | null, show: (x: number) => string) => (v === null ? '–' : show(v))

const columns = (since: string): Column<ArmRow>[] => [
  {
    key: 'model',
    header: 'Model asked for',
    value: r => r.model,
    cell: r => (
      <TextLink to={armLink(r, since)}>
        <span className="font-mono">{r.model}</span>
      </TextLink>
    ),
  },
  {
    key: 'served',
    header: 'Served by',
    value: r => r.served_by,
    cell: r => <span className="font-mono">{r.served_by}</span>,
  },
  {
    key: 'tools',
    header: 'Tool options',
    value: r => r.tools,
    cell: r => r.tools || '–',
  },
  {
    key: 'size',
    header: 'Size',
    value: r => r.size,
    cell: r => r.size || 'all',
  },
  {
    key: 'reviews',
    header: 'Reviews',
    numeric: true,
    value: r => r.reviews,
    cell: r => <TextLink to={armLink(r, since)}>{format.integer(r.reviews)}</TextLink>,
  },
  {
    key: 'prs',
    header: 'PRs',
    numeric: true,
    value: r => r.prs,
    cell: r => format.integer(r.prs),
  },
  {
    key: 'failed',
    header: 'Failed',
    numeric: true,
    value: r => r.failed,
    cell: r => (r.failed ? <TextLink to={armLink(r, since, 'failed')}>{format.integer(r.failed)}</TextLink> : '0'),
  },
  {
    key: 'stale',
    header: 'Stale',
    numeric: true,
    value: r => r.stale,
    cell: r => format.integer(r.stale),
  },
  {
    key: 'errors',
    header: 'Errors',
    numeric: true,
    value: r => r.errors,
    cell: r => (
      <span
        title={Object.entries(r.error_kinds)
          .map(([k, n]) => `${k} ${n}`)
          .join(', ')}
      >
        {format.integer(r.errors)}
      </span>
    ),
  },
  {
    key: 'retried',
    header: 'Retried',
    numeric: true,
    value: r => r.retried,
    cell: r => format.integer(r.retried),
  },
  {
    key: 'minutes',
    header: 'Median min',
    numeric: true,
    value: r => r.median_minutes ?? -1,
    cell: r => dash(r.median_minutes, x => x.toFixed(1)),
  },
  {
    key: 'turns',
    header: 'Turns',
    numeric: true,
    value: r => r.turns ?? -1,
    cell: r => dash(r.turns, x => x.toFixed(1)),
  },
  {
    key: 'cost',
    header: 'List cost',
    numeric: true,
    value: r => r.list_usd ?? -1,
    cell: r => dash(r.list_usd, x => format.currency(x, { decimals: 3 })),
  },
  {
    key: 'found',
    header: 'Found',
    numeric: true,
    value: r => r.found ?? -1,
    cell: r => dash(r.found, x => x.toFixed(2)),
  },
  {
    key: 'posted',
    header: 'Posted',
    numeric: true,
    value: r => r.posted ?? -1,
    cell: r => dash(r.posted, x => x.toFixed(2)),
  },
  {
    key: 'third',
    header: 'Others found',
    numeric: true,
    value: r => r.third_party ?? -1,
    cell: r => dash(r.third_party, x => x.toFixed(2)),
  },
  {
    key: 'acted',
    header: 'Acted on',
    numeric: true,
    value: r => r.acted_share ?? -1,
    // The share alone hides how few findings it may rest on, and how many were resolved without a change.
    cell: r => (
      <span
        title={
          r.acted_known
            ? `Of ${r.acted_known} on merged pull requests; ${dash(r.claimed_share, x => format.percent(x))} were resolved with no code change`
            : 'No finding with a known code-change status'
        }
      >
        {dash(r.acted_share, x => format.percent(x))}
      </span>
    ),
  },
  {
    key: 'lines',
    header: 'Lines',
    numeric: true,
    value: r => r.changed_lines ?? -1,
    cell: r => dash(r.changed_lines, x => format.integer(x)),
  },
  {
    key: 'peak',
    header: 'Peak (k)',
    numeric: true,
    value: r => r.peak_context ?? -1,
    cell: r => dash(r.peak_context, x => format.integer(Math.round(x / 1000))),
  },
  {
    key: 'compactions',
    header: 'Compact',
    numeric: true,
    value: r => r.compactions ?? -1,
    cell: r => dash(r.compactions, x => x.toFixed(2)),
  },
  {
    key: 'switches',
    header: 'Switch',
    numeric: true,
    value: r => r.switches ?? -1,
    cell: r => dash(r.switches, x => x.toFixed(2)),
  },
]

export function ArmsScreen() {
  const [since] = useSearchParam<string>('since', { default: '' })
  const [split] = useSearchParam<string>('split', { default: '' })
  const bySize = split === 'size'
  const load = useLoad({
    queryKey: keys.reviewArms(since, bySize),
    queryFn: () =>
      api.get('/api/reviews/arms', {
        query: { since: since || null, by_size: bySize },
      }),
  })
  return (
    <>
      <PageHeader
        title="Review configurations"
        scope="The arms used on real pull requests: models, tool options, time, cost, findings and failures. Findings, cost and time are means per finished review"
      />
      <FilterBar
        label="Split the configurations"
        fields={[
          {
            param: 'split',
            label: 'Split',
            any: 'Not split',
            options: [{ value: 'size', label: 'By pull-request size' }],
          },
        ]}
      />
      <p className="type-body-sm text-ink-soft">
        <TextLink to="/reviews">All reviews</TextLink>. Failed = ended failed; stale = the head moved first; errors = attempts that ended in
        an error; retried = errors a later attempt recovered. Others found = inline findings third-party reviewers left on the same head.
      </p>
      <DataView
        state={load}
        isEmpty={rows => rows.length === 0}
        skeleton={<TableSkeleton rows={4} columns={8} />}
        empty={<EmptyState title="No reviews yet">Reviews that reach the model are listed here, one row per configuration.</EmptyState>}
      >
        {rows => (
          <DataTable
            caption="Review configurations"
            rows={rows}
            rowKey={r => [r.model, r.served_by, r.tools, r.size].join('|')}
            columns={columns(since)}
            sortParam="sort"
          />
        )}
      </DataView>
    </>
  )
}
