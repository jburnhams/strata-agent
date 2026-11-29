import { delay, HttpResponse, http } from 'msw'
import type { EventRecord, RunSummary, Settings, TemplateRecord } from '../api'
import { defaultSettings, initialEvents, initialRuns, initialTemplates, systemNearlyFull as nearlyFull, systemStatus } from './fixtures'

export const mock = {
  settings: { ...defaultSettings } as Settings,
  runs: [...initialRuns] as RunSummary[],
  templates: [...initialTemplates] as TemplateRecord[],
  events: { ...initialEvents } as Record<number, EventRecord[]>,
}

export function resetMock() {
  mock.settings = { ...defaultSettings }
  mock.runs = [...initialRuns]
  mock.templates = [...initialTemplates]
  mock.events = { ...initialEvents }
}

const at = (path: string) => `*${path}`

export const paths = {
  health: '/api/health',
  system: '/api/system',
  settings: '/api/settings',
  runs: '/api/runs',
  run: '/api/runs/:id',
  runEvents: '/api/runs/:id/events',
  templates: '/api/templates',
  template: '/api/templates/:id',
} as const

const refused = (detail: string, status = 400) => HttpResponse.json({ detail }, { status })

export const handlers = [
  http.get(at(paths.health), () => HttpResponse.json({ ok: true, version: systemStatus.version, commit: systemStatus.commit })),
  http.get(at(paths.system), () => HttpResponse.json({ ...systemStatus, runs: mock.runs.length, templates: mock.templates.length })),
  http.get(at(paths.settings), () => HttpResponse.json(mock.settings)),
  http.put(at(paths.settings), async ({ request }) => {
    const body = (await request.json()) as Partial<Settings>
    if (body.default_priority !== undefined && !['high', 'normal', 'low'].includes(body.default_priority)) {
      return refused('default_priority: must be one of high, normal, low')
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
      outcome: null,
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
        payload: { model: entry.model, priority: entry.priority, template: entry.template_name },
        created: entry.created,
      },
    ]
    return HttpResponse.json(entry)
  }),
  http.get(at(paths.run), ({ params }) => {
    const found = mock.runs.find(r => r.id === Number(params.id))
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
  http.get(at(paths.templates), () => HttpResponse.json(mock.templates)),
  http.post(at(paths.templates), async ({ request }) => {
    const b = (await request.json()) as {
      name?: string
      description?: string
      system_prompt?: string
      model?: string | null
      priority?: Settings['default_priority'] | null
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
        budgets: { max_turns: 20, max_tokens_in: 500_000, max_cost_usd: 5.0, overflow_stub_floor: 200 },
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
]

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
