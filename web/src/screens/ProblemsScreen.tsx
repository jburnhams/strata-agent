// The one question: "What tool or harness defects have agents reported, and which are still open?"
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
import { api, keys, type ProblemReportOut, type ProblemStatus, statusTone } from '../api'

export function ProblemsScreen() {
  const queryClient = useQueryClient()
  const load = useLoad({ queryKey: keys.problems, queryFn: () => api.get('/api/problems') })

  const setStatus = async (row: ProblemReportOut, status: ProblemStatus) => {
    await api.patch('/api/problems/{problem_id}', {
      path: { problem_id: row.id },
      json: { status },
    })
    await queryClient.invalidateQueries({ queryKey: keys.problems })
  }

  const columns: Column<ProblemReportOut>[] = [
    {
      key: 'priority',
      header: 'Priority',
      value: p => p.priority,
      cell: p => <Status tone={statusTone(p.priority)}>{p.priority}</Status>,
    },
    {
      key: 'subject',
      header: 'Subject',
      value: p => `${p.subject_kind}:${p.subject_name}`,
      cell: p => (
        <span className="font-mono type-body-sm">
          {p.subject_kind}:{p.subject_name}
        </span>
      ),
    },
    {
      key: 'problem',
      header: 'Problem & expected',
      value: p => p.problem,
      cell: p => (
        <div className="grid gap-1">
          <span>{p.problem}</span>
          <span className="type-body-sm text-ink-soft">Expected: {p.expected}</span>
          {p.workaround && <span className="type-body-sm text-ink-soft">Workaround: {p.workaround}</span>}
        </div>
      ),
    },
    {
      key: 'run',
      header: 'Run',
      value: p => p.run_id ?? 0,
      cell: p => (p.run_id !== null ? <TextLink to={`/runs/${p.run_id}`}>#{p.run_id}</TextLink> : '—'),
    },
    {
      key: 'status',
      header: 'Status',
      value: p => p.status,
      cell: p => <Status tone={statusTone(p.status)}>{p.status}</Status>,
    },
    {
      key: 'created',
      header: 'Reported',
      value: p => p.created,
      cell: p => format.dateTime(p.created),
    },
    {
      key: 'actions',
      header: 'Actions',
      hideHeader: true,
      cell: p =>
        p.status === 'resolved' ? (
          <RowAction label="Reopen" subject={`problem #${p.id}`} onClick={() => void setStatus(p, 'open')} />
        ) : (
          <RowAction label="Resolve" subject={`problem #${p.id}`} onClick={() => void setStatus(p, 'resolved')} />
        ),
    },
  ]

  const rows = load.status === 'ready' ? load.data : []
  const openCount = rows.filter(p => p.status === 'open').length
  const blockerCount = rows.filter(p => p.status === 'open' && p.priority === 'blocker').length
  const impairmentCount = rows.filter(p => p.status === 'open' && p.priority === 'impairment').length

  return (
    <>
      <PageHeader title="Problems" scope="Agent-reported tool defects and missing capabilities queued for human triage" />

      <MetricStrip label="Problem queue summary">
        <Metric label="Open" value={format.integer(openCount)} />
        <Metric label="Blockers" value={format.integer(blockerCount)} />
        <Metric label="Impairments" value={format.integer(impairmentCount)} />
        <Metric label="Total" value={format.integer(rows.length)} />
      </MetricStrip>

      <DataView
        state={load}
        isEmpty={items => items.length === 0}
        skeleton={<TableSkeleton rows={4} columns={6} />}
        empty={
          <EmptyState title="No problems reported">
            When an agent hits a broken tool or missing capability via ReportProblem, it will appear here for triage.
          </EmptyState>
        }
      >
        {items => <DataTable caption="Reported problems" rows={items} rowKey={p => String(p.id)} columns={columns} sortParam="sort" />}
      </DataView>
    </>
  )
}
