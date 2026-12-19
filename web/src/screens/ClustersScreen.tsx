// The one question: "Which distinct issues have agents reported, how many reports does each have, and which are still open?"
import { useQueryClient } from '@tanstack/react-query'
import {
  type Column,
  DataTable,
  DataView,
  EmptyState,
  format,
  Metric,
  MetricStrip,
  PageHeader,
  RowAction,
  Status,
  Tabs,
  TableSkeleton,
  useLoad,
} from 'strata-react'
import { api, type ClusterOut, keys } from '../api'

const tabs = [
  { value: 'problem', label: 'Problems' },
  { value: 'learning', label: 'Learnings' },
]

export function ClustersScreen() {
  return (
    <>
      <PageHeader
        title="Issues"
        scope="Reports that say the same thing, grouped by what they say; one line for each issue, most open blockers first"
      />
      <Tabs param="kind" items={tabs} label="Kind of report">
        {kind => <Groups kind={kind === 'learning' ? 'learning' : 'problem'} />}
      </Tabs>
    </>
  )
}

function Groups({ kind }: { kind: 'problem' | 'learning' }) {
  const queryClient = useQueryClient()
  const load = useLoad({
    queryKey: keys.clusters(kind),
    queryFn: () => api.get('/api/clusters', { query: { kind } }),
  })

  const setStatus = async (row: ClusterOut, status: string) => {
    await api.patch('/api/clusters/{cluster_id}', { path: { cluster_id: row.id }, json: { status } })
    await queryClient.invalidateQueries({ queryKey: keys.clusters(kind) })
    await queryClient.invalidateQueries({ queryKey: kind === 'problem' ? keys.problems : keys.learnings })
  }
  const done = kind === 'problem' ? 'resolved' : 'rejected'
  const doneLabel = kind === 'problem' ? 'Resolve all' : 'Reject all'
  const reopened = kind === 'problem' ? 'open' : 'candidate'

  const columns: Column<ClusterOut>[] = [
    {
      key: 'title',
      header: 'Issue',
      value: g => g.title,
      cell: g => (
        <div className="grid gap-1">
          <span className="type-body-strong">{g.title}</span>
          {g.summary && <span className="type-body-sm text-ink-soft">{g.summary}</span>}
          <span className="font-mono type-body-sm text-ink-soft">{g.subjects.join(', ')}</span>
          {g.groups > 1 && <span className="type-body-sm text-ink-soft">{`Said in ${format.integer(g.groups)} different ways`}</span>}
        </div>
      ),
    },
    { key: 'size', header: 'Reports', value: g => g.size, cell: g => format.integer(g.size) },
    { key: 'open', header: 'Open', value: g => g.open, cell: g => format.integer(g.open) },
    ...(kind === 'problem'
      ? [
          {
            key: 'blockers',
            header: 'Blockers',
            value: (g: ClusterOut) => g.blockers,
            cell: (g: ClusterOut) => (g.blockers > 0 ? <Status tone="danger">{format.integer(g.blockers)}</Status> : '—'),
          },
        ]
      : []),
    { key: 'runs', header: 'Runs', value: g => g.runs, cell: g => format.integer(g.runs) },
    { key: 'last', header: 'Latest', value: g => g.last, cell: g => format.dateTime(g.last) },
    {
      key: 'actions',
      header: 'Actions',
      hideHeader: true,
      cell: g =>
        g.open === 0 ? (
          <RowAction label="Reopen all" subject={`issue #${g.id}`} onClick={() => void setStatus(g, reopened)} />
        ) : (
          <RowAction label={doneLabel} subject={`issue #${g.id}`} onClick={() => void setStatus(g, done)} />
        ),
    },
  ]

  const rows = load.status === 'ready' ? load.data : []
  const reports = rows.reduce((n, g) => n + g.size, 0)
  const open = rows.reduce((n, g) => n + g.open, 0)

  return (
    <>
      <MetricStrip label="Issue summary">
        <Metric label="Issues" value={format.integer(rows.length)} />
        <Metric label="Reports" value={format.integer(reports)} />
        <Metric label="Open reports" value={format.integer(open)} />
        <Metric label="Open issues" value={format.integer(rows.filter(g => g.open > 0).length)} />
      </MetricStrip>
      <DataView
        state={load}
        isEmpty={items => items.length === 0}
        skeleton={<TableSkeleton rows={4} columns={6} />}
        empty={
          <EmptyState title="No issues grouped yet">
            The worker groups new reports as they arrive; run <code>strata-agent clusters refresh</code> to group the ones already filed.
          </EmptyState>
        }
      >
        {items => <DataTable caption="Issues" rows={items} rowKey={g => String(g.id)} columns={columns} sortParam="sort" />}
      </DataView>
    </>
  )
}
