// The one question: "What has the review poller seen on my PRs, what did it do with each, and what did that cost?"
// Every PR head the poller looked at is one row (reviewed, skipped with its reason, or failed). The list is read a page at a time over
// the server's shared Page shape (useInfiniteLoad -> InfiniteList, the same as every long list in the Strata apps); the filters and the sort
// are held in the URL (a review list can be linked, and survives a reload) and are the server's, so a long history is never fetched whole.
import { useEffect, useState } from 'react'
import {
  apiPage,
  EmptyState,
  Field,
  format,
  InfiniteList,
  Input,
  Metric,
  MetricStrip,
  NativeSelect,
  PageHeader,
  Skeleton,
  Status,
  TextLink,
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

export const statuses = ['done', 'skipped', 'failed', 'running', 'stale', 'replaced', 'superseded'] as const

type Sort = (typeof sorts)[number]['value']
const isSort = (raw: string): raw is Sort => sorts.some(s => s.value === raw)

/** What a review cost, as "$0.0000 charged, $0.0498 at list price" while a model is free, or the one figure when they agree. */
export function describeCost(r: Pick<ReviewItem, 'cost_usd' | 'list_cost_usd'>): string {
  if (r.cost_usd <= 0 && r.list_cost_usd <= 0) return 'no cost reported'
  if (Math.abs(r.list_cost_usd - r.cost_usd) < 1e-9) return format.currency(r.cost_usd, { decimals: 4 })
  return `${format.currency(r.cost_usd, { decimals: 4 })} charged, ${format.currency(r.list_cost_usd, { decimals: 4 })} at list price`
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
        {r.run_id !== null && r.run_id !== undefined && (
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

export function ReviewsScreen() {
  const [repo] = useSearchParam<string>('repo', { default: '' })
  const [status] = useSearchParam<string>('status', { default: '' })
  const [sort] = useSearchParam<Sort>('sort', { default: 'updated', parse: isSort })
  const [order] = useSearchParam<'asc' | 'desc'>('order', { default: 'desc', parse: v => v === 'asc' || v === 'desc' })
  const [q, setQ] = useSearchParam<string>('q', { default: '' })
  const [number] = useSearchParam<string>('number', { default: '' })

  // The text box keeps what is typed; the URL (and so the query) follows a moment after the last keystroke.
  const [typed, setTyped] = useState(q)
  useEffect(() => setTyped(q), [q])
  useEffect(() => {
    if (typed === q) return
    const t = setTimeout(() => setQ(typed.trim() || null), 300)
    return () => clearTimeout(t)
  }, [typed, q, setQ])

  const filters = { repo: repo || null, status: status || null, q: q || null, number: number ? Number(number) : null, sort, order }

  const summary = useLoad({
    queryKey: keys.reviewsSummary(repo, q, number),
    queryFn: () => api.get('/api/reviews/summary', { query: { repo: repo || null, q: q || null, number: number ? Number(number) : null } }),
  })
  const reviews = useInfiniteLoad({
    queryKey: keys.reviewsList(filters),
    queryFn: ({ cursor, signal }) => api.get('/api/reviews', { query: { ...filters, after: cursor ?? null, limit: PAGE_SIZE }, signal }),
    itemKey: (r: ReviewItem) => String(r.id),
    ...apiPage<ReviewItem>(),
  })

  const counts = summary.status === 'ready' ? summary.data : null
  const byStatus = (name: string) => counts?.by_status.find(s => s.status === name)?.count ?? 0
  const filtered = Boolean(repo || status || q || number)

  return (
    <>
      <PageHeader title="Reviews" scope="Every PR head the review poller looked at: reviewed, skipped with its reason, or failed" />

      <MetricStrip label="Review summary">
        <Metric label="Heads" value={counts ? format.integer(counts.total) : '…'} />
        <Metric label="Reviewed" value={counts ? format.integer(byStatus('done')) : '…'} />
        <Metric label="Skipped" value={counts ? format.integer(byStatus('skipped')) : '…'} />
        <Metric label="Failed" value={counts ? format.integer(byStatus('failed')) : '…'} />
      </MetricStrip>

      <form
        className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5"
        role="search"
        aria-label="Filter and sort reviews"
        onSubmit={e => e.preventDefault()}
      >
        <Field label="Repository">
          <NativeSelect param="repo" paramDefault="">
            <option value="">All repositories</option>
            {counts?.repos.map(r => (
              <option key={r.repo} value={r.repo}>
                {r.repo} ({r.count})
              </option>
            ))}
            {repo && !counts?.repos.some(r => r.repo === repo) && <option value={repo}>{repo}</option>}
          </NativeSelect>
        </Field>
        <Field label="Status">
          <NativeSelect param="status" paramDefault="">
            <option value="">All (attempts taken over hidden)</option>
            {statuses.map(s => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field label="Sort by">
          <NativeSelect param="sort" paramDefault="updated">
            {sorts.map(s => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field label="Order">
          <NativeSelect param="order" paramDefault="desc">
            <option value="desc">Descending</option>
            <option value="asc">Ascending</option>
          </NativeSelect>
        </Field>
        <Field label="Search" hint="repository, reason or commit">
          <Input type="search" value={typed} onChange={e => setTyped(e.target.value)} />
        </Field>
      </form>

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
        estimateSize={64}
      >
        {r => <ReviewRow r={r} />}
      </InfiniteList>
    </>
  )
}
