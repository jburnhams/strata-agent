import { delay, HttpResponse, http } from 'msw'
import type {
  AgentArmResult,
  AuthoringVerdictOut,
  BackendInfo,
  ClarifyRecord,
  ClusterOut,
  EventRecord,
  LearningCandidateOut,
  LearningStatus,
  ProblemReportOut,
  ProblemStatus,
  ReviewItem,
  RunSummary,
  Settings,
  SpinoffRecord,
  StrandedRun,
  TemplateRecord,
  VectorCandidateRecord,
  VectorItemSummary,
} from '../api'
import type { components } from '../api.generated'
import {
  armReviews,
  benchRun,
  initialArms,
  defaultSettings,
  initialEvents,
  authoringRunDoc,
  authoringRunRow,
  roundReviewDoc,
  roundReviewRow,
  initialClusters,
  initialLearnings,
  initialProblems,
  initialReviews,
  initialRuns,
  initialTemplates,
  initialVectorBackends,
  initialVectorCandidates,
  initialVectorItems,
  systemNearlyFull as nearlyFull,
  systemStatus,
} from './fixtures'

// Valid 1x1 white PNG for mocked /api/artifacts/:sha/raw image fetches in jsdom/Storybook/Playwright.
const TINY_PNG = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC'), c =>
  c.charCodeAt(0),
)

type RunPlanMock = {
  start_sha256: string | null
  start_model: string
  steps: { role: string; model: string; sent: string; answer: string }[]
  parts: { element: string; run_id: number; sha256: string | null }[]
}

export const mock = {
  settings: { ...defaultSettings } as Settings,
  runs: [...initialRuns] as RunSummary[],
  pictures: {} as Record<number, { sha256: string; label: string }[]>,
  plans: {} as Record<number, RunPlanMock>,
  templates: [...initialTemplates] as TemplateRecord[],
  events: { ...initialEvents } as Record<number, EventRecord[]>,
  problems: [...initialProblems] as ProblemReportOut[],
  verdicts: [] as AuthoringVerdictOut[],
  learnings: [...initialLearnings] as LearningCandidateOut[],
  clusters: [...initialClusters] as ClusterOut[],
  reviews: [...initialReviews] as ReviewItem[],
  vectorBackends: [...initialVectorBackends] as BackendInfo[],
  vectorItems: [...initialVectorItems] as VectorItemSummary[],
  vectorGates: {} as Record<number, components['schemas']['GateRecord'][]>,
  questions: {} as Record<number, ClarifyRecord[]>,
  spinoffs: {} as Record<number, SpinoffRecord[]>,
  vectorCandidates: { ...initialVectorCandidates } as Record<number, VectorCandidateRecord[]>,
}

export function resetMock() {
  mock.settings = { ...defaultSettings }
  mock.runs = [...initialRuns]
  mock.pictures = {}
  mock.plans = {}
  mock.templates = [...initialTemplates]
  mock.pictures = {}
  mock.events = { ...initialEvents }
  mock.problems = [...initialProblems]
  mock.verdicts = []
  mock.learnings = [...initialLearnings]
  mock.clusters = [...initialClusters]
  mock.vectorBackends = [...initialVectorBackends]
  mock.vectorItems = [...initialVectorItems]
  mock.vectorGates = {}
  mock.reviews = [...initialReviews]
  mock.questions = {}
  mock.spinoffs = {}
  mock.vectorCandidates = { ...initialVectorCandidates }
}

export function vectorGateFixture(state: 'open' | 'expired' | 'superseded') {
  const candidate = (initialVectorCandidates[1] ?? [])[0] as VectorCandidateRecord
  return {
    id: 1,
    gate_ref: 'gate_e0000000001',
    kind: 'edge_approval',
    pipeline_run_id: 1,
    run_id: 1,
    candidate_id: candidate.id,
    bound_digest: candidate.svg_sha256,
    expires: '2026-12-12T00:00:00Z',
    state,
    decision: null,
    replied_by: null,
    resolved: null,
  } satisfies components['schemas']['GateRecord']
}

/** A question a run asked with `AskUser`, as the server answers it. */
export function questionFixture(runId: number, state: 'open' | 'resolved' | 'expired' = 'open'): ClarifyRecord {
  return {
    id: 1,
    run_id: runId,
    kind: 'clarify',
    state,
    question: 'Which colour should the sky be?',
    context: 'The brief says both blue and grey.',
    options: [
      { id: 'o1', label: 'Blue' },
      { id: 'o2', label: 'Grey' },
    ],
    action: null,
    execute_run_id: null,
    channel: null,
    principal_set: ['principal'],
    mirrored: false,
    replies: [],
    bound_digest: 'b'.repeat(64),
    created: '2026-12-09T10:00:00Z',
    expires: '2026-12-16T10:00:00Z',
    answer: state === 'resolved' ? 'Slightly darker' : null,
    option_id: state === 'resolved' ? 'o2' : null,
    replied_by: state === 'resolved' ? 'owner' : null,
    resolved: state === 'open' ? null : '2026-12-09T11:00:00Z',
  }
}

/** A proposal a run made: waiting on the person, started on its own, or not started because a rule stopped it. */
export function spinoffFixture(runId: number, variant: 'waiting' | 'started' | 'declined' | 'dropped' = 'waiting'): SpinoffRecord {
  const gated = variant === 'waiting' || variant === 'dropped'
  return {
    id: 1,
    gate_ref: gated ? 'gate_s0000000001' : null,
    parent_run_id: runId,
    relation: 'follows_this',
    edge_id: 'follow',
    title: 'Update the parser docs',
    rationale: 'The docs name the old option, and that is outside the files this run may touch.',
    paths: ['docs/'],
    kinds: [],
    state: variant === 'declined' ? 'declined' : 'filed',
    reason: variant === 'declined' ? 'depth' : null,
    created: '2026-12-11T09:00:00Z',
    child_pipeline_run_id: variant === 'declined' ? null : 7,
    child_run_id: variant === 'started' ? 11 : null,
    child_status: variant === 'declined' ? null : variant === 'started' ? 'running' : variant === 'dropped' ? 'abandoned' : 'waiting',
    gate_state: variant === 'waiting' ? 'open' : variant === 'dropped' ? 'expired' : null,
    bound_digest: gated ? 'd'.repeat(64) : null,
    expires: gated ? '2026-12-18T09:00:00Z' : null,
    decision: null,
    replied_by: null,
    resolved: variant === 'dropped' ? '2026-12-18T09:00:00Z' : null,
    answerable_by: ['principal'],
  }
}

/** A question also posted on a pull request, with what people said there: a participant's note, a bot's, and (once
 * answered) the principal's reply. */
export function channelFixture(runId: number, state: 'open' | 'resolved' = 'open'): ClarifyRecord {
  const base = questionFixture(runId, state)
  return {
    ...base,
    channel: 'octo/app#7',
    principal_set: ['pr_author', { named: { type: 'user', id: 'ada' } }, { team: 'acme/core' }],
    mirrored: state === 'resolved',
    replies: [
      {
        id: 1,
        channel: 'github_pr',
        author: 'visitor',
        sender: 'participant',
        text: 'I prefer grey, honestly',
        option_id: null,
        match: 'none',
        acted_on: false,
        created: '2026-12-09T10:30:00Z',
      },
      {
        id: 2,
        channel: 'github_pr',
        author: 'ci-helper[bot]',
        sender: 'automation',
        text: 'blue',
        option_id: 'o1',
        match: 'exact',
        acted_on: false,
        created: '2026-12-09T10:31:00Z',
      },
      ...(state === 'resolved'
        ? [
            {
              id: 3,
              channel: 'github_pr',
              author: 'octo',
              sender: 'principal' as const,
              text: 'grey',
              option_id: 'o2',
              match: 'exact' as const,
              acted_on: true,
              created: '2026-12-09T11:00:00Z',
            },
          ]
        : []),
      ...(state === 'resolved'
        ? [
            {
              id: 4,
              channel: 'github_pr',
              author: 'octo',
              sender: 'principal' as const,
              text: 'actually blue',
              option_id: 'o1',
              match: 'exact' as const,
              acted_on: false,
              created: '2026-12-09T12:00:00Z',
            },
          ]
        : []),
    ],
    replied_by: state === 'resolved' ? 'octo' : null,
    answer: null,
  }
}

/** An approval a run asked for with `AskUser kind=approve`: one named action, fixed Approve and Decline options. */
export function approvalFixture(
  runId: number,
  state: 'open' | 'resolved' | 'expired' = 'open',
  executeRunId: number | null = null,
): ClarifyRecord {
  return {
    ...questionFixture(runId, state),
    id: 2,
    kind: 'approve_action',
    question: 'Push the typo fix?',
    context: '',
    options: [
      { id: 'approve', label: 'Approve' },
      { id: 'decline', label: 'Decline' },
    ],
    action: {
      operation: 'push',
      target: 'origin/main',
      steps: 'git push origin HEAD:main',
      staged_paths: ['notes.md'],
    },
    execute_run_id: executeRunId,
    answer: null,
    option_id: state === 'resolved' ? 'approve' : null,
  }
}

const at = (path: string) => `*${path}`

const strandedSummary: RunSummary = {
  ...initialRuns[0],
  id: 4,
  template_name: 'round_template',
  status: 'queued',
  priority: 'low',
  turns: 0,
  pending_llm_job_id: null,
  pipeline_run_id: null,
  outcome: null,
}

export const strandedRuns: StrandedRun[] = [
  { id: 4, template_name: 'round_template', status: 'queued', priority: 'low', reason: 'waiting_allowance', since: '2026-12-31T06:00:00Z' },
]

export const paths = {
  health: '/api/health',
  system: '/api/system',
  settings: '/api/settings',
  runs: '/api/runs',
  strandedRuns: '/api/runs/stranded',
  run: '/api/runs/:id',
  runEvents: '/api/runs/:id/events',
  runChildren: '/api/runs/:id/children',
  runPictures: '/api/runs/:id/pictures',
  runPlan: '/api/runs/:id/plan',
  runQuestions: '/api/runs/:id/questions',
  runSpinoffs: '/api/runs/:id/spinoffs',
  questionReply: '/api/questions/:id/replies',
  reviewRetry: '/api/reviews/:id/retry',
  templates: '/api/templates',
  template: '/api/templates/:id',
  artifactRaw: '/api/artifacts/:sha/raw',
  vectorBackends: '/api/vectorise/backends',
  vectorItems: '/api/vectorise/items',
  vectorSeed: '/api/vectorise/items/seed',
  vectorItem: '/api/vectorise/items/:id',
  vectorSweep: '/api/vectorise/items/:id/sweep',
  vectorGates: '/api/vectorise/items/:id/gates',
  gateReply: '/api/gates/:id/replies',
  vectorAgent: '/api/vectorise/items/:id/agent',
  problems: '/api/problems',
  problem: '/api/problems/:id',
  authoring: '/api/authoring',
  authoringRun: '/api/authoring/:id',
  authoringVerdicts: '/api/authoring/:id/verdicts',
  roundReviews: '/api/round-reviews',
  roundReview: '/api/round-reviews/:id',
  clusters: '/api/clusters',
  cluster: '/api/clusters/:id',
  learnings: '/api/learnings',
  learning: '/api/learnings/:id',
  reviews: '/api/reviews',
  reviewsSummary: '/api/reviews/summary',
  reviewArms: '/api/reviews/arms',
  benchRuns: '/api/bench/runs',
  benchRun: '/api/bench/runs/:id',
} as const

const refused = (detail: string, status = 400) => HttpResponse.json({ detail }, { status })

/** What the server derives from the newest verdict, for the list and for the run. */
const standing = () => ({ verdict: mock.verdicts[0]?.verdict ?? null, verdict_reason: mock.verdicts[0]?.reason ?? ('' as const) })

/** The reviews a request's filters leave, in the order its sort asks (what the server's `GET /api/reviews` does, in memory). */
function filteredReviews(url: URL): ReviewItem[] {
  const get = (k: string) => url.searchParams.get(k)
  const repo = get('repo')
  const status = get('status')
  const q = (get('q') ?? '').toLowerCase()
  const number = get('number')
  const model = get('model')
  const sort = get('sort') ?? 'updated'
  const sign = get('order') === 'asc' ? 1 : -1
  const key = (r: ReviewItem): string | number =>
    ({
      updated: r.updated,
      created: r.created,
      repo: r.repo,
      number: r.number,
      status: r.status,
      findings: r.findings_total,
      posted: r.findings_posted,
      cost: r.list_cost_usd,
    })[sort] ?? r.updated
  return mock.reviews
    .filter(r => (status ? r.status === status : !['replaced', 'superseded'].includes(r.status)))
    .filter(r => !repo || r.repo.toLowerCase().includes(repo.toLowerCase()))
    .filter(r => !number || r.number === Number(number))
    .filter(r => !model || (model.startsWith('glm') && armReviews.includes(r.id)))
    .filter(r => !q || r.repo.toLowerCase().includes(q) || r.detail.toLowerCase().includes(q) || r.head_sha.startsWith(q))
    .sort((a, b) => (key(a) < key(b) ? -sign : key(a) > key(b) ? sign : sign * (a.id - b.id)))
}

export const handlers = [
  http.get(at(paths.reviewArms), ({ request }) => {
    const bySize = new URL(request.url).searchParams.get('by_size') === 'true'
    return HttpResponse.json(bySize ? initialArms.map(a => ({ ...a, size: '100-499' })) : initialArms)
  }),
  http.get(at(paths.reviewsSummary), ({ request }) => {
    const withoutStatus = new URL(request.url)
    withoutStatus.searchParams.delete('status') // the status counts are of every status: only the other filters narrow them
    const rows = filteredReviews(withoutStatus)
    const count = <K extends string>(by: (r: ReviewItem) => K) =>
      [...new Set(rows.map(by))].map(k => ({
        k,
        n: rows.filter(r => by(r) === k).length,
      }))
    return HttpResponse.json({
      total: rows.length,
      by_status: count(r => r.status).map(({ k, n }) => ({
        status: k,
        count: n,
      })),
      repos: [...new Set(mock.reviews.map(r => r.repo))].sort().map(r => ({
        repo: r,
        count: mock.reviews.filter(x => x.repo === r).length,
      })),
    })
  }),
  http.get(at(paths.reviews), ({ request }) => {
    const url = new URL(request.url)
    const rows = filteredReviews(url)
    const limit = Number(url.searchParams.get('limit') ?? 50)
    const start = Number(url.searchParams.get('after') ?? 0)
    const items = rows.slice(start, start + limit)
    return HttpResponse.json({
      items,
      next: start + limit < rows.length ? String(start + limit) : null,
      total: rows.length,
    })
  }),
  http.get(at(paths.benchRuns), () => HttpResponse.json([benchRun.run])),
  http.get(at(paths.benchRun), ({ params }) =>
    Number(params.id) === benchRun.run.id ? HttpResponse.json(benchRun) : refused(`no benchmark run ${String(params.id)}`, 404),
  ),
  http.get(at(paths.health), () =>
    HttpResponse.json({
      ok: true,
      version: systemStatus.version,
      commit: systemStatus.commit,
    }),
  ),
  http.get(at(paths.system), () =>
    HttpResponse.json({
      ...systemStatus,
      runs: mock.runs.length,
      templates: mock.templates.length,
    }),
  ),
  http.get(at(paths.settings), () => HttpResponse.json(mock.settings)),
  http.put(at(paths.settings), async ({ request }) => {
    const body = (await request.json()) as Partial<Settings>
    if (body.default_priority !== undefined && !['urgent', 'high', 'normal', 'low'].includes(body.default_priority)) {
      return refused('default_priority: must be one of urgent, high, normal, low')
    }
    mock.settings = { ...mock.settings, ...body }
    return HttpResponse.json(mock.settings)
  }),
  http.get(at(paths.runs), () => HttpResponse.json(mock.runs)),
  http.post(at(paths.runs), async ({ request }) => {
    const b = (await request.json()) as {
      initial_user_message?: string
      template_name?: string | null
      model?: string | null
      priority?: Settings['default_priority'] | null
    }
    const prompt = (b.initial_user_message ?? '').trim()
    if (!prompt) return refused('Enter a task prompt for the run.')
    const id = Math.max(0, ...mock.runs.map(r => r.id)) + 1
    const entry: RunSummary = {
      id,
      template_name: b.template_name?.trim() || 'adhoc',
      template_version: 1,
      status: 'queued',
      priority: b.priority ?? mock.settings.default_priority,
      model: b.model?.trim() || mock.settings.default_model,
      resolved_model: null,
      pending_llm_job_id: null,
      parent_run_id: null,
      pipeline_run_id: null,
      stage_name: null,
      turns: 0,
      tokens_in: 0,
      tokens_out: 0,
      cache_read: 0,
      cache_write: 0,
      cost_usd: 0,
      list_cost_usd: 0,
      unpriced_requests: 0,
      effective_cost_usd: null,
      thinking_returned: 0,
      thinking_sent: 0,
      outcome: null,
      digest: null,
      created: '2026-11-29T13:00:00Z',
      updated: '2026-11-29T13:00:00Z',
    }
    mock.runs = [entry, ...mock.runs]
    mock.events[id] = [
      {
        id: id * 10,
        run_id: id,
        seq: 1,
        kind: 'run_started',
        payload: {
          model: entry.model,
          priority: entry.priority,
          template: entry.template_name,
        },
        created: entry.created,
      },
    ]
    return HttpResponse.json(entry)
  }),
  http.get(at(paths.strandedRuns), () => HttpResponse.json(strandedRuns)),
  http.get(at(paths.run), ({ params }) => {
    const id = Number(params.id)
    const found = mock.runs.find(r => r.id === id) ?? (id === strandedSummary.id ? strandedSummary : undefined)
    return found ? HttpResponse.json(found) : refused(`There is no run ${String(params.id)}.`, 404)
  }),
  http.delete(at(paths.run), ({ params }) => {
    const found = mock.runs.find(r => r.id === Number(params.id))
    if (!found) return refused(`There is no run ${String(params.id)}.`, 404)
    mock.runs = mock.runs.filter(r => r !== found)
    return HttpResponse.json(found)
  }),
  http.get(at(paths.runEvents), ({ params }) => {
    const id = Number(params.id)
    const found = mock.runs.find(r => r.id === id)
    if (!found) return refused(`There is no run ${String(params.id)}.`, 404)
    return HttpResponse.json(mock.events[id] ?? [])
  }),
  http.get(at(paths.runChildren), ({ params }) => {
    const id = Number(params.id)
    const found = mock.runs.find(r => r.id === id)
    if (!found) return refused(`There is no run ${String(params.id)}.`, 404)
    return HttpResponse.json(mock.runs.filter(r => r.parent_run_id === id))
  }),
  http.get(at(paths.runPictures), ({ params }) => {
    const id = Number(params.id)
    if (!mock.runs.some(r => r.id === id)) return refused(`There is no run ${String(params.id)}.`, 404)
    return HttpResponse.json(mock.pictures[id] ?? [])
  }),
  http.get(at(paths.runPlan), ({ params }) => {
    const id = Number(params.id)
    if (!mock.runs.some(r => r.id === id)) return refused(`There is no run ${String(params.id)}.`, 404)
    return HttpResponse.json(mock.plans[id] ?? { start_sha256: null, start_model: '', steps: [], parts: [] })
  }),
  http.get(at(paths.runQuestions), ({ params }) => {
    const id = Number(params.id)
    if (!mock.runs.some(r => r.id === id)) return refused(`There is no run ${String(params.id)}.`, 404)
    return HttpResponse.json(mock.questions[id] ?? [])
  }),
  http.get(at(paths.runSpinoffs), ({ params }) => {
    const id = Number(params.id)
    if (!mock.runs.some(r => r.id === id)) return refused(`There is no run ${String(params.id)}.`, 404)
    const proposals = mock.spinoffs[id] ?? []
    // A started proposal links to its child's run page, so that run exists once the proposal says it does.
    for (const p of proposals) {
      const childId = p.child_run_id
      if (childId != null && !mock.runs.some(r => r.id === childId)) {
        const child: RunSummary = {
          ...(mock.runs[0] as RunSummary),
          id: childId,
          parent_run_id: p.parent_run_id,
          pipeline_run_id: p.child_pipeline_run_id,
          template_name: 'adhoc',
          status: 'running',
          turns: 0,
          cost_usd: 0,
          list_cost_usd: 0,
          unpriced_requests: 0,
          outcome: null,
        }
        mock.runs = [...mock.runs, child]
      }
    }
    return HttpResponse.json(proposals)
  }),
  http.post(at(paths.reviewRetry), ({ params }) => {
    const i = mock.reviews.findIndex(r => r.id === Number(params.id))
    const review = mock.reviews[i]
    if (!review) return refused(`There is no review ${String(params.id)}.`, 404)
    if (review.status !== 'failed') return refused(`Review ${review.id} is ${review.status}: only a failed review can be retried.`, 409)
    const asked = {
      ...review,
      detail: `requested: retry asked for on the Reviews page; it failed with: ${review.detail}`,
    }
    mock.reviews[i] = asked
    return HttpResponse.json(asked)
  }),
  http.post(at(paths.questionReply), async ({ params, request }) => {
    const body = (await request.json()) as {
      bound_digest: string
      option_id: string | null
      text: string | null
    }
    const gate = Object.values(mock.questions)
      .flat()
      .find(g => g.id === Number(params.id))
    if (!gate) return refused(`There is no question ${String(params.id)}.`, 404)
    if (gate.state !== 'open' || gate.bound_digest !== body.bound_digest) {
      return refused('This question is no longer open for that answer.')
    }
    // A yes with no note on an approval starts a fresh run (here run 9) and ends the asking one; anything else resumes it.
    const executes = gate.kind === 'approve_action' && body.option_id === 'approve' && !body.text
    const answered = {
      ...gate,
      state: 'resolved' as const,
      option_id: body.option_id,
      answer: body.text,
      replied_by: 'owner',
      execute_run_id: executes ? 9 : null,
    }
    mock.questions[gate.run_id] = (mock.questions[gate.run_id] ?? []).map(g => (g.id === gate.id ? answered : g))
    const asking = mock.runs.find(r => r.id === gate.run_id)
    mock.runs = mock.runs.map(r => (r.id === gate.run_id ? { ...r, status: executes ? 'done' : 'queued' } : r))
    if (executes && asking) {
      // The child the server queues: it exists (so the link opens) and has not started.
      const child: RunSummary = {
        ...asking,
        id: 9,
        status: 'queued',
        parent_run_id: asking.id,
        turns: 0,
        outcome: null,
        digest: null,
      }
      mock.runs = [child, ...mock.runs]
    }
    return HttpResponse.json(answered)
  }),
  http.get(at(paths.templates), () => HttpResponse.json(mock.templates)),
  http.post(at(paths.templates), async ({ request }) => {
    const b = (await request.json()) as {
      name?: string
      description?: string
      system_prompt?: string
      model?: string | null
      priority?: Settings['default_priority'] | null
      spinoffs?: TemplateRecord['spec']['spinoffs']
      continuations?: TemplateRecord['spec']['continuations']
    }
    const name = (b.name ?? '').trim()
    if (!name) return refused('Enter a template name.')
    const id = Math.max(0, ...mock.templates.map(t => t.id)) + 1
    const prev = mock.templates.filter(t => t.name === name).reduce((m, t) => Math.max(m, t.version), 0)
    const rec: TemplateRecord = {
      id,
      name,
      version: prev + 1,
      description: (b.description ?? '').trim(),
      spec: {
        system_prompt: b.system_prompt ?? '',
        model: b.model?.trim() || mock.settings.default_model,
        priority: b.priority ?? mock.settings.default_priority,
        spinoffs: b.spinoffs ?? null,
        continuations: b.continuations ?? [],
        budgets: {
          max_turns: 20,
          max_tokens_in: 500_000,
          max_cost_usd: 5.0,
          reader_cost_usd: 0,
          reader_tokens_in: 0,
          max_seconds: null,
          overflow_stub_floor: 200,
          consecutive_error_note_threshold: 3,
          context_restarts: 0,
          context_high_water_tokens: null,
        },
        criteria: [],
      },
      digest: 'd'.repeat(64),
      created: '2026-11-29T13:00:00Z',
    }
    mock.templates = [rec, ...mock.templates]
    return HttpResponse.json(rec)
  }),
  http.delete(at(paths.template), ({ params }) => {
    const found = mock.templates.find(t => t.id === Number(params.id))
    if (!found) return refused(`There is no template ${String(params.id)}.`, 404)
    mock.templates = mock.templates.filter(t => t !== found)
    return HttpResponse.json(found)
  }),
  http.get(at(paths.artifactRaw), () => new HttpResponse(TINY_PNG, { headers: { 'Content-Type': 'image/png' } })),
  http.get(at(paths.vectorBackends), () => HttpResponse.json(mock.vectorBackends)),
  http.get(at(paths.vectorItems), () => HttpResponse.json(mock.vectorItems)),
  http.post(at(paths.vectorSeed), () => {
    if (mock.vectorItems.length === 0) mock.vectorItems = [...initialVectorItems]
    return HttpResponse.json(mock.vectorItems)
  }),
  http.get(at(paths.vectorItem), ({ params }) => {
    const id = Number(params.id)
    const item = mock.vectorItems.find(i => i.id === id)
    if (!item) return refused(`There is no vectorisation item #${String(params.id)}.`, 404)
    return HttpResponse.json({
      item,
      candidates: mock.vectorCandidates[id] ?? [],
    })
  }),
  http.post(at(paths.vectorSweep), ({ params }) => {
    const id = Number(params.id)
    const item = mock.vectorItems.find(i => i.id === id)
    if (!item) return refused(`There is no vectorisation item #${String(params.id)}.`, 404)
    const existing = mock.vectorCandidates[id] ?? []
    const next =
      existing.length > 0
        ? existing
        : (initialVectorCandidates[1] ?? []).map(c => ({
            ...c,
            item_id: id,
          }))
    mock.vectorCandidates[id] = next
    const updated: VectorItemSummary = {
      ...item,
      candidate_count: next.length,
      best_iou: next[0]?.metrics.foreground_iou ?? null,
      best_segments: next[0]?.metrics.complexity.segment_count ?? null,
    }
    mock.vectorItems = mock.vectorItems.map(i => (i.id === id ? updated : i))
    return HttpResponse.json({ item: updated, candidates: next })
  }),
  // A Haiku arm: a new run, and the arm's candidate added to the item (as the server records the best scene).
  http.get(at(paths.vectorGates), ({ params }) => HttpResponse.json(mock.vectorGates[Number(params.id)] ?? [])),
  http.post(at(paths.gateReply), async ({ params, request }) => {
    const body = (await request.json()) as components['schemas']['ReplyRequest']
    const proposal = Object.values(mock.spinoffs)
      .flat()
      .find(p => p.gate_ref === params.id)
    if (proposal) {
      if (proposal.gate_state !== 'open' || `sha256:${proposal.bound_digest}` !== body.bound_digest)
        return refused('This approval is no longer open for that proposal.')
      const approved = body.option_id === 'approve'
      const answered: SpinoffRecord = {
        ...proposal,
        gate_state: 'resolved',
        decision: approved ? 'approve' : 'reject',
        replied_by: 'owner',
        resolved: '2026-12-11T10:00:00Z',
        child_run_id: approved ? 11 : null,
        child_status: approved ? 'running' : 'abandoned',
      }
      mock.spinoffs[proposal.parent_run_id] = (mock.spinoffs[proposal.parent_run_id] ?? []).map(p => (p.id === proposal.id ? answered : p))
      const resolvedAt = answered.resolved ?? '2026-12-11T10:00:00Z'
      const view: components['schemas']['GateView'] = {
        id: proposal.gate_ref ?? '',
        kind: 'spinoff_approval',
        run_id: proposal.parent_run_id,
        state: 'resolved',
        question: {
          text: `Start this work: ${proposal.title}?`,
          context: proposal.rationale,
          options: [
            { id: 'approve', label: 'Start this work', implication: null },
            { id: 'reject', label: 'Do not start', implication: null },
          ],
          action: null,
        },
        bound_digest: `sha256:${proposal.bound_digest}`,
        principal_set: ['principal'],
        answerable_by_note: 'May be answered by the people allowed to direct this bot.',
        channels: [],
        replies: [
          {
            id: `${proposal.gate_ref}-reply`,
            at: resolvedAt,
            channel: 'ui',
            author: { type: 'user', id: 'owner' },
            from: 'principal',
            text: '',
            option_id: answered.decision,
            match: 'exact',
            acted_on: true,
          },
        ],
        resolution: {
          reply_id: `${proposal.gate_ref}-reply`,
          outcome: approved ? 'continue' : 'decline',
          run_id: approved ? answered.child_run_id : null,
        },
        expires_at: proposal.expires ?? resolvedAt,
        created_at: proposal.created,
        pipeline_run_id: null, // the real API gives the parent's pipeline run, which the proposal record does not carry
        stage: null,
        edge_id: proposal.edge_id,
      }
      return HttpResponse.json(view)
    }
    const gate = Object.values(mock.vectorGates)
      .flat()
      .find(g => g.gate_ref === params.id)
    if (!gate || gate.state !== 'open' || `sha256:${gate.bound_digest}` !== body.bound_digest)
      return refused('This approval is no longer open for that SVG.')
    gate.state = 'resolved'
    gate.decision = body.option_id as 'approve' | 'reject'
    gate.replied_by = 'owner'
    gate.resolved = new Date().toISOString()
    const replyId = `${gate.gate_ref}-reply`
    const view: components['schemas']['GateView'] = {
      id: gate.gate_ref,
      kind: 'edge_approval',
      run_id: gate.run_id,
      state: 'resolved',
      question: {
        text: 'Approve this vectorisation?',
        context: `Candidate ${gate.candidate_id}.`,
        options: [
          { id: 'approve', label: 'Approve', implication: null },
          { id: 'reject', label: 'Reject', implication: null },
        ],
        action: null,
      },
      bound_digest: `sha256:${gate.bound_digest}`,
      principal_set: ['principal'],
      answerable_by_note: 'May be answered by the people allowed to direct this bot.',
      channels: [],
      replies: [
        {
          id: replyId,
          at: gate.resolved,
          channel: 'ui',
          author: { type: 'user', id: 'owner' },
          from: 'principal',
          text: '',
          option_id: gate.decision,
          match: 'exact',
          acted_on: true,
        },
      ],
      resolution: {
        reply_id: replyId,
        outcome: gate.decision === 'approve' ? 'continue' : 'decline',
        run_id: null,
      },
      expires_at: gate.expires,
      created_at: gate.expires,
      pipeline_run_id: gate.pipeline_run_id,
      stage: null,
      edge_id: 'review',
    }
    return HttpResponse.json(view)
  }),
  http.post(at(paths.vectorAgent), async ({ params, request }) => {
    const id = Number(params.id)
    const item = mock.vectorItems.find(i => i.id === id)
    if (!item) return refused(`There is no vectorisation item #${String(params.id)}.`, 404)
    const b = (await request.json()) as {
      arm: AgentArmResult['arm']
      require_approval?: boolean
    }
    const runId = Math.max(0, ...mock.runs.map(r => r.id)) + 1
    const run: RunSummary = {
      ...(mock.runs[0] as RunSummary),
      id: runId,
      template_name: b.arm,
      status: 'done',
      priority: 'high',
      model: 'claude-haiku-5-5-api',
      resolved_model: 'claude-haiku-5-5',
    }
    mock.runs = [run, ...mock.runs]
    const base = (initialVectorCandidates[1] ?? [])[0] as VectorCandidateRecord
    const candidate: VectorCandidateRecord = {
      ...base,
      id: 900 + runId,
      item_id: id,
      backend: b.arm,
      preset: 'clean',
      pareto: true,
    }
    mock.vectorCandidates[id] = [candidate, ...(mock.vectorCandidates[id] ?? [])]
    if (b.require_approval) {
      mock.vectorGates[id] = [
        {
          id: runId,
          gate_ref: `gate_e${String(runId).padStart(10, '0')}`,
          kind: 'edge_approval',
          pipeline_run_id: runId,
          run_id: runId,
          candidate_id: candidate.id,
          bound_digest: candidate.svg_sha256,
          expires: new Date(Date.now() + 7 * 86400_000).toISOString(),
          state: 'open',
          decision: null,
          replied_by: null,
          resolved: null,
        },
        ...(mock.vectorGates[id] ?? []),
      ]
    }
    const result: AgentArmResult = { arm: b.arm, item_id: id, run, candidate }
    return HttpResponse.json(result)
  }),
  http.get(at(paths.problems), ({ request }) => {
    const url = new URL(request.url)
    const runIdParam = url.searchParams.get('run_id')
    const rows = runIdParam ? mock.problems.filter(p => p.run_id === Number(runIdParam)) : mock.problems
    return HttpResponse.json(rows)
  }),
  http.patch(at(paths.problem), async ({ params, request }) => {
    const id = Number(params.id)
    const b = (await request.json()) as { status: ProblemStatus }
    const found = mock.problems.find(p => p.id === id)
    if (!found) return refused(`There is no problem report ${String(params.id)}.`, 404)
    const updated: ProblemReportOut = { ...found, status: b.status }
    mock.problems = mock.problems.map(p => (p.id === id ? updated : p))
    return HttpResponse.json(updated)
  }),
  http.get(at(paths.authoring), () => HttpResponse.json([{ ...authoringRunRow, ...standing() }])),
  http.get(at(paths.authoringRun), ({ params }) =>
    Number(params.id) === authoringRunRow.id
      ? HttpResponse.json({ ...authoringRunDoc, ...standing(), verdicts: mock.verdicts })
      : HttpResponse.json({ detail: 'authoring run does not exist' }, { status: 404 }),
  ),
  http.post(at(paths.authoringVerdicts), async ({ request }) => {
    const b = (await request.json()) as Pick<AuthoringVerdictOut, 'verdict' | 'reason' | 'note' | 'version'>
    const given: AuthoringVerdictOut = {
      ...b,
      id: mock.verdicts.length + 1,
      diff: '',
      source: 'app',
      created: '2026-12-18T13:00:00Z',
    }
    mock.verdicts = [given, ...mock.verdicts]
    return HttpResponse.json(given)
  }),

  http.get(at(paths.clusters), ({ request }) => {
    const kind = new URL(request.url).searchParams.get('kind') ?? 'problem'
    return HttpResponse.json(mock.clusters.filter(c => c.kind === kind))
  }),
  http.patch(at(paths.cluster), async ({ params, request }) => {
    const id = Number(params.id)
    const b = (await request.json()) as { status: string }
    const found = mock.clusters.find(c => c.id === id)
    if (!found) return refused(`There is no report cluster ${String(params.id)}.`, 404)
    const updated: ClusterOut = { ...found, open: ['resolved', 'wontfix', 'rejected', 'promoted'].includes(b.status) ? 0 : found.size }
    mock.clusters = mock.clusters.map(c => (c.id === id ? updated : c))
    return HttpResponse.json(updated)
  }),
  http.get(at(paths.roundReviews), () => HttpResponse.json([roundReviewRow])),
  http.get(at(paths.roundReview), ({ params }) =>
    Number(params.id) === roundReviewRow.run_id
      ? HttpResponse.json(roundReviewDoc)
      : HttpResponse.json({ detail: 'run has no saved round review' }, { status: 404 }),
  ),
  http.get(at(paths.learnings), ({ request }) => {
    const url = new URL(request.url)
    const runIdParam = url.searchParams.get('run_id')
    const rows = runIdParam ? mock.learnings.filter(l => l.run_id === Number(runIdParam)) : mock.learnings
    return HttpResponse.json(rows)
  }),
  http.patch(at(paths.learning), async ({ params, request }) => {
    const id = Number(params.id)
    const b = (await request.json()) as { status: LearningStatus }
    const found = mock.learnings.find(l => l.id === id)
    if (!found) return refused(`There is no learning candidate ${String(params.id)}.`, 404)
    const updated: LearningCandidateOut = { ...found, status: b.status }
    mock.learnings = mock.learnings.map(l => (l.id === id ? updated : l))
    return HttpResponse.json(updated)
  }),
]

export const benchEmpty = http.get(at(paths.benchRuns), () => HttpResponse.json([]))
export const problemsEmpty = http.get(at(paths.problems), () => HttpResponse.json([]))
export const clustersEmpty = http.get(at(paths.clusters), () => HttpResponse.json([]))
export const learningsEmpty = http.get(at(paths.learnings), () => HttpResponse.json([]))

export const vectorItemsEmpty = http.get(at(paths.vectorItems), () => HttpResponse.json([]))

export const runsEmpty = http.get(at(paths.runs), () => HttpResponse.json([]))
export const runsSlow = http.get(at(paths.runs), async () => {
  await delay('infinite')
  return HttpResponse.json([])
})
export const runsError = http.get(at(paths.runs), () => refused('The database could not be read.', 503))
export const templatesEmpty = http.get(at(paths.templates), () => HttpResponse.json([]))
export const templatesError = http.get(at(paths.templates), () => refused('The database could not be read.', 503))
export const systemNearlyFull = http.get(at(paths.system), () => HttpResponse.json(nearlyFull))
export const systemUnread = http.get(at(paths.system), () =>
  HttpResponse.json({
    ...systemStatus,
    commit: null,
    folders: [],
  }),
)
export const noStrandedRuns = http.get(at(paths.strandedRuns), () => HttpResponse.json([]))
export const strandedError = http.get(at(paths.strandedRuns), () => refused('The server is restarting.', 503))
export const systemError = http.get(at(paths.system), () => refused('The server is restarting.', 503))
export const systemLoading = http.get(at(paths.system), async () => {
  await delay('infinite')
  return HttpResponse.json(systemStatus)
})
export const settingsError = http.get(at(paths.settings), () => refused('The settings file could not be read.', 503))
export const settingsLoading = http.get(at(paths.settings), async () => {
  await delay('infinite')
  return HttpResponse.json(defaultSettings)
})
export const saveSettingsFails = http.put(at(paths.settings), () => refused('The settings file could not be written.', 503))
