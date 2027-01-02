// The one question: "What has the review poller seen on my PRs, what did it do with each, and what did that cost?"
// Every PR head the poller looked at is one row (reviewed, skipped with its reason, or failed). The list is read a page at a time over
// the server's shared Page shape (useInfiniteLoad -> InfiniteList, the same as every long list in the Strata apps); the filters and the sort
// are held in the URL (a review list can be linked, and survives a reload) and are the server's, so a long history is never fetched whole.
import { useQueryClient } from '@tanstack/react-query'
import {
  apiPage,
  AsyncButton,
  FilterBar,
  EmptyState,
  format,
  InfiniteList,
  LoadError,
  Metric,
  MetricStrip,
  PageHeader,
  Skeleton,
  Status,
  TextLink,
  useAsyncAction,
  useInfiniteLoad,
  useLoad,
  useSearchParam,
} from 'strata-react'
import { api, keys, type ReviewItem, statusTone } from '../api'

/** Reviews per page: a screenful or two, so the first page is quick. */
export const PAGE_SIZE = 40

export const sorts = [
  { value: 'updated', label: 'Last updated' },
  { value: 'created', label: 'First seen' },
  { value: 'repo', label: 'Repository' },
  { value: 'number', label: 'PR number' },
  { value: 'status', label: 'Status' },
  { value: 'findings', label: 'Findings' },
  { value: 'posted', label: 'Comments posted' },
  { value: 'cost', label: 'Cost at list price' },
] as const

export const statuses = ['done', 'skipped', 'failed', 'running', 'queued', 'stale', 'replaced', 'superseded'] as const

type Sort = (typeof sorts)[number]['value']
const isSort = (raw: string): raw is Sort => sorts.some(s => s.value === raw)

/** What a review cost, as "$0.0000 charged, $0.0498 at list price" while a model is free, or the one figure when they agree. */
export function describeCost(r: Pick<ReviewItem, 'cost_usd' | 'list_cost_usd' | 'effective_cost_usd'>): string {
  const paid =
    r.effective_cost_usd && Math.abs(r.effective_cost_usd - r.cost_usd) > 1e-9
      ? `, about ${format.currency(r.effective_cost_usd, { decimals: 4 })} paid`
      : ''
  if (r.cost_usd <= 0 && r.list_cost_usd <= 0) return 'no cost reported'
  if (Math.abs(r.list_cost_usd - r.cost_usd) < 1e-9) return format.currency(r.cost_usd, { decimals: 4 }) + paid
  return `${format.currency(r.cost_usd, { decimals: 4 })} charged, ${format.currency(r.list_cost_usd, { decimals: 4 })} at list price${paid}`
}

/** Run a failed review again from where it failed: the poller's next pass takes it, so the row says so and the list is read again. */
function RetryButton({ review }: { review: ReviewItem }) {
  const queryClient = useQueryClient()
  const retry = useAsyncAction(async () => {
    await api.post('/api/reviews/{review_id}/retry', {
      path: { review_id: review.id },
    })
    await queryClient.invalidateQueries({ queryKey: keys.reviews })
  })
  return (
    <AsyncButton
      variant="outline"
      size="sm"
      phase={retry.phase}
      error={retry.error}
      labels={{ idle: 'Retry', pending: 'Asking…', done: 'Asked' }}
      onClick={() => void retry.run()}
    />
  )
}

function ReviewRow({ r }: { r: ReviewItem }) {
  return (
    <div className="grid gap-1 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <a className="font-medium underline-offset-2 hover:underline" href={r.pull_url} target="_blank" rel="noreferrer">
          {r.repo}#{r.number}
        </a>
        <Status tone={statusTone(r.status)}>{r.status}</Status>
        <span className="font-mono type-body-sm text-ink-soft">{r.head_sha.slice(0, 8)}</span>
        <span className="ml-auto type-body-sm text-ink-soft tabular-nums" title={format.dateTime(r.updated)}>
          {format.ago(r.updated)}
        </span>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 type-body-sm text-ink-soft">
        {r.detail && <span className="min-w-0 break-words">{r.detail}</span>}
        {r.findings_total > 0 && (
          <span>
            {r.review_url ? (
              <a href={r.review_url} target="_blank" rel="noreferrer" className="underline-offset-2 hover:underline">
                {format.count(r.findings_posted, 'comment')} posted
              </a>
            ) : (
              <>{format.count(r.findings_posted, 'comment')} posted</>
            )}{' '}
            of {format.count(r.findings_total, 'finding')}
          </span>
        )}
        {r.turns > 0 && <span>{format.count(r.turns, 'turn')}</span>}
        {r.turns > 0 && (
          <span title="errors (retries): tool calls, model calls, agent runs">
            errors (retries): tool {r.friction.tool_errors} ({r.friction.tool_retries}), model {r.friction.llm_errors} (
            {r.friction.llm_retries}), agent {r.friction.agent_errors} ({r.friction.agent_retries})
          </span>
        )}
        {r.status === 'failed' && !r.detail.startsWith('requested:') && <RetryButton review={r} />}
        {r.run_id !== null && (
          <>
            <span>{describeCost(r)}</span>
            <TextLink to={`/runs/${r.run_id}`}>Transcript</TextLink>
          </>
        )}
      </div>
    </div>
  )
}

function RowsSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="grid">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="grid gap-2 py-3">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-3.5 w-1/2" />
        </div>
      ))}
    </div>
  )
}

/** The PR number in the URL as a number, or null when it is not one (a mistyped link is "no filter", never NaN). */
export const numberParam = (raw: string): number | null => (/^\d+$/.test(raw) ? Number(raw) : null)

export function ReviewsScreen() {
  const [repo] = useSearchParam<string>('repo', { default: '' })
  const [status] = useSearchParam<string>('status', { default: '' })
  const [sort] = useSearchParam<Sort>('sort', {
    default: 'updated',
    parse: isSort,
  })
  const [order] = useSearchParam<'asc' | 'desc'>('order', {
    default: 'desc',
    parse: v => v === 'asc' || v === 'desc',
  })
  const [q] = useSearchParam<string>('q', { default: '' })
  const [number] = useSearchParam<string>('number', { default: '' })
  const pr = numberParam(number)
  // One review configuration (a row of the Arms page): the reviews of that arm only.
  const [model] = useSearchParam<string>('model', { default: '' })
  const [servedBy] = useSearchParam<string>('served_by', { default: '?' })
  const [tools] = useSearchParam<string>('tools', { default: '' })
  const [size] = useSearchParam<string>('size', { default: '' })
  const [since] = useSearchParam<string>('since', { default: '' })
  const arm = model ? { model, served_by: servedBy, tools, size, since: since || null } : {}

  const filters = {
    repo: repo || null,
    status: status || null,
    q: q || null,
    number: pr,
    sort,
    order,
    ...arm,
  }

  const summary = useLoad({
    queryKey: keys.reviewsSummary(repo, q, number, arm),
    queryFn: () =>
      api.get('/api/reviews/summary', {
        query: { repo: repo || null, q: q || null, number: pr, ...arm },
      }),
  })
  const reviews = useInfiniteLoad({
    queryKey: keys.reviewsList(filters),
    queryFn: ({ cursor, signal }) =>
      api.get('/api/reviews', {
        query: { ...filters, after: cursor ?? null, limit: PAGE_SIZE },
        signal,
      }),
    itemKey: (r: ReviewItem) => String(r.id),
    ...apiPage<ReviewItem>(),
  })

  const counts = summary.status === 'ready' ? summary.data : null
  const byStatus = (name: string) => counts?.by_status.find(s => s.status === name)?.count ?? 0
  const filtered = Boolean(repo || status || q || pr !== null || model)
  const repos = (counts?.repos ?? []).map(r => ({
    value: r.repo,
    label: `${r.repo} (${r.count})`,
  }))
  if (repo && !repos.some(r => r.value === repo)) repos.push({ value: repo, label: repo })

  return (
    <>
      <PageHeader title="Reviews" scope="Every PR head the review poller looked at: reviewed, skipped with its reason, or failed" />
      <p className="type-body-sm text-ink-soft">
        {model ? (
          <>
            Only reviews asked of <span className="font-mono">{model}</span> and served by <span className="font-mono">{servedBy}</span>
            {tools ? `, ${tools}` : ''}
            {size ? `, ${size}` : ''}. <TextLink to="/reviews">Show all</TextLink> ·{' '}
            <TextLink to="/reviews/arms">All configurations</TextLink>
          </>
        ) : (
          <TextLink to="/reviews/arms">Compare review configurations</TextLink>
        )}
      </p>

      {summary.status === 'error' ? (
        <LoadError message={summary.message} retry={summary.retry} />
      ) : (
        <MetricStrip label="Review summary">
          <Metric label="Heads" value={counts ? format.integer(counts.total) : '…'} />
          <Metric label="Reviewed" value={counts ? format.integer(byStatus('done')) : '…'} />
          <Metric label="Skipped" value={counts ? format.integer(byStatus('skipped')) : '…'} />
          <Metric label="Failed" value={counts ? format.integer(byStatus('failed')) : '…'} />
        </MetricStrip>
      )}

      <FilterBar
        label="Filter and sort reviews"
        search={{
          param: 'q',
          label: 'Search',
          placeholder: 'repository, reason or commit',
        }}
        fields={[
          {
            param: 'repo',
            label: 'Repository',
            any: 'All repositories',
            options: repos,
          },
          {
            param: 'status',
            label: 'Status',
            any: 'All (attempts taken over hidden)',
            options: statuses.map(s => ({ value: s, label: s })),
          },
          {
            param: 'sort',
            label: 'Sort by',
            any: 'Last updated',
            options: sorts.filter(s => s.value !== 'updated').map(s => ({ value: s.value, label: s.label })),
            more: true,
          },
          {
            param: 'order',
            label: 'Order',
            any: 'Descending',
            options: [{ value: 'asc', label: 'Ascending' }],
            more: true,
          },
        ]}
      />

      <InfiniteList
        state={reviews}
        label="Reviews"
        moreLabel="Show more reviews"
        skeleton={<RowsSkeleton rows={8} />}
        moreSkeleton={<RowsSkeleton />}
        empty={
          <EmptyState title={filtered ? 'No review matches' : 'No reviews yet'}>
            {filtered ? 'Change or clear a filter to see more.' : 'When the poller looks at a PR it will be listed here.'}
          </EmptyState>
        }
        end={filtered ? 'That is every review that matches.' : 'That is every review.'}
        scroll="page"
        listClassName="grid"
      >
        {r => <ReviewRow r={r} />}
      </InfiniteList>
    </>
  )
}
