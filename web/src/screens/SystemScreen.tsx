// The one question: "Is strata-agent healthy, and will its disk hold?"
import type { ReactNode } from 'react'
import {
  type Column,
  CompositionBar,
  crossedThreshold,
  DataTable,
  DataView,
  EmptyState,
  format,
  LinkCard,
  LinkCardList,
  Meter,
  type MeterThreshold,
  PageHeader,
  Skeleton,
  StaleNotice,
  Status,
  TableSkeleton,
  TextLink,
  useLoad,
} from 'strata-react'
import { api, type Folder, keys, type StrandedRun, type SystemStatus } from '../api'

export const diskThresholds: MeterThreshold[] = [
  { at: 0.8, tone: 'warning', label: 'Filling up' },
  { at: 0.95, tone: 'danger', label: 'Nearly full' },
]

export function ofSize(used: number, size: number) {
  const unit = format.byteUnit(size)
  return `${format.bytes(used, unit)} of ${format.bytes(size, unit)}`
}

export type Disk = { size: number; used: number; free: number }

export function homeDisk(s: SystemStatus): Disk | undefined {
  const home = s.folders?.find((f: Folder) => f.name === 'home')
  if (home?.total_bytes == null || home.free_bytes == null) return undefined
  return { size: home.total_bytes, used: home.total_bytes - home.free_bytes, free: home.free_bytes }
}

export function describeDisk(s: SystemStatus, answering = true): string {
  const disk = homeDisk(s)
  if (!disk) return answering ? 'Everything is running. The data disk could not be read.' : 'The server is not answering.'
  const share = disk.used / disk.size
  const crossed = crossedThreshold(share, diskThresholds)
  const left = `${format.bytes(disk.free)} free`
  if (!answering) return `The server is not answering. When last read, the data disk was ${format.percent(share)} full, with ${left}.`
  if (!crossed) return `Everything is running. The data disk is ${format.percent(share)} full, with ${left}.`
  return crossed.tone === 'danger'
    ? `The data disk is ${format.percent(share)} full, with ${left}. Free space before runs stop saving.`
    : `The data disk is ${format.percent(share)} full, with ${left}. Nothing needs doing yet.`
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-6">
      <dt className="w-28 shrink-0 text-muted-foreground">{term}</dt>
      <dd>{children}</dd>
    </div>
  )
}

const strandedWhy: Record<StrandedRun['reason'], string> = {
  waiting_allowance: 'Waiting for a plan to have allowance',
  lapsed_lease: 'Its worker stopped and none has taken it over',
  not_started: 'Queued and never started',
}

const strandedColumns: Column<StrandedRun>[] = [
  { key: 'run', header: 'Run', value: r => r.id, cell: r => <TextLink to={`/runs/${r.id}`}>{`Run ${r.id}`}</TextLink> },
  { key: 'template', header: 'Template', value: r => r.template_name, cell: r => r.template_name },
  { key: 'why', header: 'Why', value: r => strandedWhy[r.reason], cell: r => strandedWhy[r.reason] },
  { key: 'since', header: 'Since', value: r => r.since, cell: r => format.dateTime(r.since) },
]

/** Runs that should be moving and are not, so a spent plan or a dead worker is seen without opening each run. */
function Stranded() {
  const load = useLoad({ queryKey: keys.strandedRuns, queryFn: () => api.get('/api/runs/stranded'), refetchInterval: 60_000 })
  return (
    <section aria-labelledby="stranded" className="grid gap-3">
      <h2 id="stranded" className="type-heading">
        Stranded runs
      </h2>
      <DataView
        state={load}
        isEmpty={rows => rows.length === 0}
        skeleton={<TableSkeleton />}
        staleNotice={stale => <StaleNotice stale={stale} shown={when => `This list is from ${when}.`} />}
        empty={<EmptyState title="No run is stranded">Every queued and running run is moving.</EmptyState>}
      >
        {rows => <DataTable caption="Stranded runs" rows={rows} rowKey={r => String(r.id)} columns={strandedColumns} />}
      </DataView>
    </section>
  )
}

function SystemSkeleton() {
  return (
    <div className="grid gap-10" aria-hidden>
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-24 w-full max-w-xl" />
    </div>
  )
}

export function SystemScreen() {
  const load = useLoad({ queryKey: keys.system, queryFn: () => api.get('/api/system') as Promise<SystemStatus>, refetchInterval: 60_000 })
  const answering = !(load.status === 'ready' && load.stale)

  return (
    <>
      <PageHeader
        title="System"
        scope="This computer, checked every minute"
        finding={load.status === 'ready' ? { text: describeDisk(load.data, answering) } : undefined}
      />
      <DataView
        state={load}
        isEmpty={() => false}
        skeleton={<SystemSkeleton />}
        staleNotice={stale => <StaleNotice stale={stale} shown={when => `These readings are from ${when}.`} />}
        empty={<EmptyState title="No readings">The server sent nothing to report.</EmptyState>}
      >
        {s => {
          const disk = homeDisk(s)
          const home = s.folders?.find(f => f.name === 'home')
          return (
            <div className="grid gap-10">
              <section aria-labelledby="disk" className="grid max-w-xl gap-3">
                <h2 id="disk" className="type-heading">
                  Data disk
                </h2>
                <p className="type-body-sm text-muted-foreground">
                  Settings, database, and artifacts live in{' '}
                  <span className="font-mono text-foreground">{home?.path ?? format.missing}</span>.
                </p>
                {disk ? (
                  <>
                    <Meter
                      label="Data disk space used"
                      value={disk.used}
                      max={disk.size}
                      thresholds={diskThresholds}
                      detail={ofSize(disk.used, disk.size)}
                    />
                    <CompositionBar
                      label={`${format.bytes(disk.size)} in all`}
                      parts={[
                        { key: 'app', label: 'strata-agent data', value: s.home_bytes },
                        { key: 'other', label: 'Everything else', value: Math.max(0, disk.used - s.home_bytes) },
                      ]}
                      total={disk.size}
                      restLabel="Free"
                      formatValue={v => format.bytes(v)}
                    />
                  </>
                ) : (
                  <p className="type-body-sm">The disk could not be read.</p>
                )}
              </section>

              <section aria-labelledby="running" className="grid gap-3">
                <h2 id="running" className="type-heading">
                  Running
                </h2>
                <dl className="grid max-w-xl gap-2 type-body-sm">
                  <Fact term="Server">
                    {answering ? <Status tone="success">Answering</Status> : <Status tone="danger">Not answering</Status>}
                    <span className="ml-2 tabular-nums">version {s.version}</span>
                  </Fact>
                  <Fact term="Started">{format.dateTime(s.started_at)}</Fact>
                  <Fact term="Source">
                    <span className="font-mono">{s.commit ? s.commit.slice(0, 12) : 'Installed package'}</span>
                  </Fact>
                  <Fact term="Python">
                    <span className="tabular-nums">{s.python}</span>
                  </Fact>
                  <Fact term="Platform">{s.platform}</Fact>
                  <Fact term="Runs">
                    <span className="tabular-nums">{format.integer(s.runs)}</span>
                  </Fact>
                  <Fact term="Templates">
                    <span className="tabular-nums">{format.integer(s.templates)}</span>
                  </Fact>
                  <Fact term="Artifacts">
                    <span className="tabular-nums">{format.integer(s.artifacts)}</span>
                  </Fact>
                </dl>
              </section>

              <Stranded />

              <section aria-labelledby="next" className="grid gap-3">
                <h2 id="next" className="type-heading">
                  Go to
                </h2>
                <LinkCardList label="Places to go from here">
                  <LinkCard to="/settings" title="Settings" description="Configure strata-models URL, default model, and priority." />
                  <LinkCard href={api.url('/api/docs')} title="API reference" description="Interactive OpenAPI reference." />
                  <LinkCard href={api.url('/api/health')} title="Health check" description="JSON status endpoint." />
                </LinkCardList>
              </section>
            </div>
          )
        }}
      </DataView>
    </>
  )
}
