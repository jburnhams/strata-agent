// The one question: "How do baseline vectorisations of this illustration compare on fidelity and complexity?"
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useParams } from 'react-router'
import {
  AsyncButton,
  ButtonLink,
  type Column,
  Compare,
  type CompareMode,
  DataTable,
  DataView,
  EmptyState,
  format,
  Metric,
  MetricStrip,
  PageHeader,
  RowAction,
  Skeleton,
  Status,
  TextLink,
  Thumbnail,
  useAsyncAction,
  useLoad,
} from 'strata-react'
import { type AgentArmResult, api, keys, type VectorCandidateRecord } from '../api'
import type { components } from '../api.generated'

type GateRecord = components['schemas']['GateRecord']

function CandidateReview({ gate, refresh }: { gate: GateRecord; refresh: () => Promise<void> }) {
  const submit = (decision: 'approve' | 'reject') => async () => {
    try {
      await api.post('/api/gates/{gate_id}/replies', {
        path: { gate_id: gate.gate_ref },
        json: { option_id: decision, bound_digest: `sha256:${gate.bound_digest}` },
      })
    } finally {
      await refresh()
    }
  }
  const approve = useAsyncAction(submit('approve'))
  const reject = useAsyncAction(submit('reject'))
  if (gate.state !== 'open') {
    const accepted = gate.decision === 'approve'
    const label = gate.decision ? (accepted ? 'Approved' : 'Rejected') : gate.state === 'expired' ? 'Review expired' : 'Review superseded'
    return (
      <span role="status" aria-label="Candidate review">
        <Status tone={accepted ? 'success' : 'neutral'}>{label}</Status>
      </span>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Candidate approval" role="group">
      <Status tone="neutral">Awaiting approval</Status>
      <AsyncButton
        variant="outline"
        phase={approve.phase}
        error={approve.error}
        disabled={reject.phase === 'pending'}
        labels={{ idle: 'Approve SVG', pending: 'Approving…', done: 'Approved' }}
        onClick={() => void approve.run()}
      />
      <AsyncButton
        variant="outline"
        phase={reject.phase}
        error={reject.error}
        disabled={approve.phase === 'pending'}
        labels={{ idle: 'Reject SVG', pending: 'Rejecting…', done: 'Rejected' }}
        onClick={() => void reject.run()}
      />
    </div>
  )
}

export function VectoriseDetailScreen() {
  const params = useParams()
  const itemId = Number(params.id)
  const queryClient = useQueryClient()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [mode, setMode] = useState<CompareMode>('side')

  const detailLoad = useLoad({
    queryKey: keys.vectoriseItem(itemId),
    queryFn: async () => {
      const path = { item_id: itemId }
      const [detail, gates] = await Promise.all([
        api.get('/api/vectorise/items/{item_id}', { path }),
        api.get('/api/vectorise/items/{item_id}/gates', { path }),
      ])
      return { ...detail, gates }
    },
  })

  const sweep = useAsyncAction(async () => {
    await api.post('/api/vectorise/items/{item_id}/sweep', { path: { item_id: itemId }, json: {} })
    await queryClient.invalidateQueries({ queryKey: keys.vectoriseItem(itemId) })
    await queryClient.invalidateQueries({ queryKey: keys.vectoriseItems })
  })

  // Haiku through strata-models, synchronously (priority high): a run takes seconds and costs a fraction of a cent, so the
  // page waits for it and then shows the arm's candidate beside the baselines, with a link to the run's step-by-step trace.
  const [lastRun, setLastRun] = useState<AgentArmResult | null>(null)
  const runArm = (arm: AgentArmResult['arm']) => async () => {
    const res = await api.post('/api/vectorise/items/{item_id}/agent', {
      path: { item_id: itemId },
      json: { arm, policy: 'clean', priority: 'high', max_turns: 10, require_approval: true },
    })
    setLastRun(res)
    if (res.candidate) setSelectedId(res.candidate.id)
    await queryClient.invalidateQueries({ queryKey: keys.vectoriseItem(itemId) })
    await queryClient.invalidateQueries({ queryKey: keys.runs })
  }
  const direct = useAsyncAction(runArm('arm_c_haiku_direct'))
  const harness = useAsyncAction(runArm('arm_g_haiku_harness'))

  const columns: Column<VectorCandidateRecord>[] = [
    {
      key: 'backend',
      header: 'Candidate',
      value: c => `${c.backend}:${c.preset}`,
      cell: c => (
        <span className="font-mono">
          {c.backend}:{c.preset}
        </span>
      ),
    },
    {
      key: 'pareto',
      header: 'Frontier',
      value: c => (c.pareto ? 1 : 0),
      cell: c => <Status tone={c.pareto ? 'success' : 'neutral'}>{c.pareto ? 'pareto' : 'dominated'}</Status>,
    },
    {
      key: 'iou',
      header: 'IoU',
      value: c => c.metrics.foreground_iou,
      numeric: true,
      cell: c => format.percent(c.metrics.foreground_iou),
    },
    {
      key: 'ssim',
      header: 'SSIM',
      value: c => c.metrics.ssim,
      numeric: true,
      cell: c => format.decimal(c.metrics.ssim),
    },
    {
      key: 'chamfer',
      header: 'Chamfer (px)',
      value: c => c.metrics.chamfer_px,
      numeric: true,
      cell: c => format.decimal(c.metrics.chamfer_px),
    },
    {
      key: 'segments',
      header: 'Segments',
      value: c => c.metrics.complexity.segment_count,
      numeric: true,
      cell: c => format.integer(c.metrics.complexity.segment_count),
    },
    {
      key: 'bytes',
      header: 'Gzip SVG',
      value: c => c.metrics.complexity.gzip_bytes,
      numeric: true,
      cell: c => format.bytes(c.metrics.complexity.gzip_bytes),
    },
    {
      key: 'actions',
      header: 'Inspect',
      hideHeader: true,
      cell: c => <RowAction label="Inspect" subject={`${c.backend}:${c.preset}`} onClick={() => setSelectedId(c.id)} />,
    },
  ]

  return (
    <>
      <PageHeader
        title={detailLoad.status === 'ready' ? detailLoad.data.item.name : `Item #${itemId}`}
        scope={detailLoad.status === 'ready' ? detailLoad.data.item.description : 'Baseline vectorisation comparison gallery'}
        actions={
          <div className="flex flex-wrap gap-2">
            <ButtonLink to="/vectorise" variant="outline">
              All items
            </ButtonLink>
            <AsyncButton
              variant="default"
              phase={sweep.phase}
              error={sweep.error}
              onClick={() => void sweep.run()}
              labels={{ idle: 'Run baseline sweep', pending: 'Sweeping…', done: 'Swept' }}
            />
            <AsyncButton
              variant="outline"
              phase={direct.phase}
              error={direct.error}
              onClick={() => void direct.run()}
              labels={{ idle: 'Haiku draws SVG', pending: 'Haiku drawing…', done: 'Drawn' }}
            />
            <AsyncButton
              variant="outline"
              phase={harness.phase}
              error={harness.error}
              onClick={() => void harness.run()}
              labels={{ idle: 'Haiku steers harness', pending: 'Haiku steering…', done: 'Steered' }}
            />
          </div>
        }
      />

      {lastRun && (
        <p className="type-body-sm">
          {lastRun.arm}: run #{lastRun.run.id} {lastRun.run.status}
          {lastRun.candidate ? `, ${format.percent(lastRun.candidate.metrics.foreground_iou)} IoU` : ', no candidate recorded'},{' '}
          {format.currency(lastRun.run.cost_usd, { decimals: 4 })}. <TextLink to={`/runs/${lastRun.run.id}`}>See each step</TextLink>
        </p>
      )}

      <DataView
        state={detailLoad}
        isEmpty={() => false}
        skeleton={<Skeleton className="h-64 w-full" />}
        empty={<EmptyState title="Item not found">This corpus item does not exist.</EmptyState>}
      >
        {detail => {
          const pending = detail.gates.find(g => g.state === 'open')
          const active = detail.candidates.find(c => c.id === (selectedId ?? pending?.candidate_id)) ?? detail.candidates[0] ?? null
          const review = detail.gates.find(g => g.candidate_id === active?.id && g.bound_digest === active?.svg_sha256)
          const sourceUrl = api.url(`/api/artifacts/${detail.item.source_sha256}/raw`)
          return (
            <div className="grid gap-6">
              <MetricStrip label="Item summary">
                <Metric label="Stratum" value={detail.item.stratum} />
                <Metric label="Size" value={`${detail.item.width}×${detail.item.height}`} />
                <Metric label="Candidates" value={format.integer(detail.item.candidate_count)} />
                <Metric label="Best IoU" value={format.percent(detail.item.best_iou)} />
              </MetricStrip>

              {active ? (
                <section aria-labelledby="compare-heading" className="grid gap-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h2 id="compare-heading" className="type-heading">
                      Comparison: {active.backend}:{active.preset}
                    </h2>
                    <TextLink href={api.url(`/api/artifacts/${active.svg_sha256}/raw`)} newTab>
                      Download SVG
                    </TextLink>
                  </div>
                  <Compare
                    label={`Compare source and ${active.backend}:${active.preset}`}
                    blind={false}
                    missing="Image unavailable"
                    mode={mode}
                    onModeChange={setMode}
                    modes={['side', 'swipe', 'fade', 'blink', 'difference', 'match']}
                    a={{
                      id: 'source',
                      label: 'Source raster',
                      media: {
                        kind: 'image',
                        src: sourceUrl,
                        alt: `${detail.item.name} source raster`,
                        size: [detail.item.width, detail.item.height],
                      },
                    }}
                    b={{
                      id: String(active.id),
                      label: `${active.backend}:${active.preset}`,
                      note: `${format.percent(active.metrics.foreground_iou)} IoU · ${format.integer(active.metrics.complexity.segment_count)} segments`,
                      media: {
                        kind: 'image',
                        src: api.url(`/api/artifacts/${active.render_sha256}/raw`),
                        alt: `${detail.item.name} rendered by ${active.backend}:${active.preset}`,
                        size: [detail.item.width, detail.item.height],
                      },
                    }}
                  />
                  {review && (
                    <CandidateReview
                      key={review.id}
                      gate={review}
                      refresh={() => queryClient.invalidateQueries({ queryKey: keys.vectoriseItem(itemId) })}
                    />
                  )}
                  <div className="grid gap-2">
                    <h3 className="type-body-sm font-medium text-muted-foreground">
                      Signed residual diff (red = missing ink, blue = excess ink)
                    </h3>
                    <Thumbnail
                      src={api.url(`/api/artifacts/${active.diff_sha256}/raw`)}
                      alt={`Signed residual diff for ${active.backend}:${active.preset}`}
                      aspect="1/1"
                      fit="contain"
                      missing="Diff unavailable"
                      className="w-48 rounded-control border border-border bg-surface-sunken"
                    />
                  </div>
                </section>
              ) : (
                <EmptyState title="No baseline candidates yet">Click Run baseline sweep above to evaluate available backends.</EmptyState>
              )}

              {detail.candidates.length > 0 && (
                <section aria-labelledby="candidates-heading" className="grid gap-3">
                  <h2 id="candidates-heading" className="type-heading">
                    Candidates & Pareto frontier
                  </h2>
                  <DataTable caption="Baseline candidates" rows={detail.candidates} rowKey={c => String(c.id)} columns={columns} />
                </section>
              )}
            </div>
          )
        }}
      </DataView>
    </>
  )
}
