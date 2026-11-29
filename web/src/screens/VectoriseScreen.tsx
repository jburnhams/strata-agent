// The one question: "What vectorisation corpus items and baseline backends are ready to sweep?"
import { useQueryClient } from '@tanstack/react-query'
import {
  AsyncButton,
  type Column,
  DataTable,
  DataView,
  EmptyState,
  format,
  PageHeader,
  Skeleton,
  Status,
  TableSkeleton,
  TextLink,
  useAsyncAction,
  useLoad,
} from 'strata-react'
import { api, keys, type VectorItemSummary } from '../api'

export function VectoriseScreen() {
  const queryClient = useQueryClient()
  const backendsLoad = useLoad({
    queryKey: keys.vectoriseBackends,
    queryFn: () => api.get('/api/vectorise/backends'),
  })
  const itemsLoad = useLoad({
    queryKey: keys.vectoriseItems,
    queryFn: () => api.get('/api/vectorise/items'),
  })

  const seed = useAsyncAction(async () => {
    await api.post('/api/vectorise/items/seed')
    await queryClient.invalidateQueries({ queryKey: keys.vectoriseItems })
  })

  const columns: Column<VectorItemSummary>[] = [
    {
      key: 'name',
      header: 'Item',
      value: item => item.name,
      cell: item => <TextLink to={`/vectorise/${item.id}`}>{item.name}</TextLink>,
    },
    { key: 'stratum', header: 'Stratum', value: item => item.stratum },
    {
      key: 'size',
      header: 'Size',
      value: item => item.width * item.height,
      cell: item => (
        <span className="font-mono tabular-nums">
          {item.width}×{item.height}
        </span>
      ),
    },
    {
      key: 'candidates',
      header: 'Candidates',
      value: item => item.candidate_count,
      numeric: true,
      cell: item => format.integer(item.candidate_count),
    },
    {
      key: 'best_iou',
      header: 'Best IoU',
      value: item => item.best_iou ?? -1,
      numeric: true,
      cell: item => format.percent(item.best_iou),
    },
    {
      key: 'best_segments',
      header: 'Min segments',
      value: item => item.best_segments ?? 0,
      numeric: true,
      cell: item => format.integer(item.best_segments),
    },
  ]

  return (
    <>
      <PageHeader
        title="Vectorise"
        scope="M3 evaluation workbench: corpus fixtures, baseline sweeps, and Pareto comparison"
        actions={
          <AsyncButton
            variant="default"
            phase={seed.phase}
            error={seed.error}
            onClick={() => void seed.run()}
            labels={{ idle: 'Seed starter corpus', pending: 'Seeding…', done: 'Seeded' }}
          />
        }
      />

      <section aria-labelledby="backends-heading" className="grid gap-3">
        <h2 id="backends-heading" className="type-heading">
          Backends
        </h2>
        <DataView
          state={backendsLoad}
          isEmpty={rows => rows.length === 0}
          skeleton={<Skeleton className="h-12 w-full" />}
          empty={<EmptyState title="No backends registered">No vectorisation backends found.</EmptyState>}
        >
          {backends => (
            <ul className="flex flex-wrap gap-3">
              {backends.map(b => (
                <li key={b.name} className="flex items-center gap-2 rounded-control border border-border px-3 py-1.5 type-body-sm">
                  <span className="font-mono font-medium">{b.name}</span>
                  <Status tone={b.available ? 'success' : 'neutral'}>{b.available ? 'ready' : 'missing'}</Status>
                </li>
              ))}
            </ul>
          )}
        </DataView>
      </section>

      <section aria-labelledby="corpus-heading" className="grid gap-3">
        <h2 id="corpus-heading" className="type-heading">
          Corpus
        </h2>
        <DataView
          state={itemsLoad}
          isEmpty={rows => rows.length === 0}
          skeleton={<TableSkeleton columns={6} rows={4} />}
          empty={<EmptyState title="Corpus is empty">Seed the starter fixtures above or run ./strata-agent vectorise seed.</EmptyState>}
        >
          {items => <DataTable caption="Vectorisation corpus" rows={items} rowKey={i => String(i.id)} columns={columns} sortParam="sort" />}
        </DataView>
      </section>
    </>
  )
}
