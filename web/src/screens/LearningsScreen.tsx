// The one question: "What candidate learnings have agents proposed, and which are promoted into future prompts?"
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
  TableSkeleton,
  TextLink,
  useLoad,
} from 'strata-react'
import { api, keys, type LearningCandidateOut, type LearningStatus, statusTone } from '../api'

export function LearningsScreen() {
  const queryClient = useQueryClient()
  const load = useLoad({ queryKey: keys.learnings, queryFn: () => api.get('/api/learnings') })

  const setStatus = async (row: LearningCandidateOut, status: LearningStatus) => {
    await api.patch('/api/learnings/{learning_id}', {
      path: { learning_id: row.id },
      json: { status },
    })
    await queryClient.invalidateQueries({ queryKey: keys.learnings })
  }

  const columns: Column<LearningCandidateOut>[] = [
    {
      key: 'category',
      header: 'Category',
      value: l => l.category,
      cell: l => <span className="font-mono type-body-sm">{l.category}</span>,
    },
    {
      key: 'subject',
      header: 'Subject',
      value: l => `${l.subject_kind}:${l.subject_name}`,
      cell: l => (
        <span className="font-mono type-body-sm">
          {l.subject_kind}:{l.subject_name}
        </span>
      ),
    },
    {
      key: 'lesson',
      header: 'Observation & implication',
      value: l => l.observation,
      cell: l => (
        <div className="grid gap-1">
          <span>{l.observation}</span>
          <span className="type-body-sm text-ink-soft">Implication: {l.implication}</span>
          <span className="type-body-sm text-ink-soft">Evidence: {l.evidence}</span>
        </div>
      ),
    },
    {
      key: 'run',
      header: 'Run',
      value: l => l.run_id ?? 0,
      cell: l => (l.run_id !== null ? <TextLink to={`/runs/${l.run_id}`}>#{l.run_id}</TextLink> : '—'),
    },
    {
      key: 'status',
      header: 'Status',
      value: l => l.status,
      cell: l => <Status tone={statusTone(l.status)}>{l.status}</Status>,
    },
    {
      key: 'created',
      header: 'Recorded',
      value: l => l.created,
      cell: l => format.dateTime(l.created),
    },
    {
      key: 'actions',
      header: 'Actions',
      hideHeader: true,
      cell: l => (
        <div className="flex gap-2">
          {l.status !== 'promoted' && (
            <RowAction label="Promote" subject={`learning #${l.id}`} onClick={() => void setStatus(l, 'promoted')} />
          )}
          {l.status !== 'rejected' && (
            <RowAction label="Reject" subject={`learning #${l.id}`} onClick={() => void setStatus(l, 'rejected')} />
          )}
          {l.status !== 'candidate' && (
            <RowAction label="Reset" subject={`learning #${l.id}`} onClick={() => void setStatus(l, 'candidate')} />
          )}
        </div>
      ),
    },
  ]

  const rows = load.status === 'ready' ? load.data : []
  const candidateCount = rows.filter(l => l.status === 'candidate').length
  const promotedCount = rows.filter(l => l.status === 'promoted').length
  const rejectedCount = rows.filter(l => l.status === 'rejected').length

  return (
    <>
      <PageHeader title="Learnings" scope="Candidate learnings captured via Retrospect — promoted entries are injected into future runs" />

      <MetricStrip label="Learning queue summary">
        <Metric label="Candidates" value={format.integer(candidateCount)} />
        <Metric label="Promoted" value={format.integer(promotedCount)} />
        <Metric label="Rejected" value={format.integer(rejectedCount)} />
        <Metric label="Total" value={format.integer(rows.length)} />
      </MetricStrip>

      <DataView
        state={load}
        isEmpty={items => items.length === 0}
        skeleton={<TableSkeleton rows={4} columns={6} />}
        empty={
          <EmptyState title="No learnings captured">
            When an agent records a reusable observation via Retrospect, it appears here for human review before promotion.
          </EmptyState>
        }
      >
        {items => <DataTable caption="Candidate learnings" rows={items} rowKey={l => String(l.id)} columns={columns} sortParam="sort" />}
      </DataView>
    </>
  )
}
