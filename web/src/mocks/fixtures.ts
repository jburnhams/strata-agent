import type { EventRecord, RunSummary, Settings, SystemStatus, TemplateRecord } from '../api'

export const defaultSettings: Settings = {
  models_url: 'http://127.0.0.1:8366',
  default_model: 'claude-haiku',
  default_priority: 'normal',
}

export const initialTemplates: TemplateRecord[] = [
  {
    id: 2,
    name: 'vectorise',
    version: 2,
    description: 'Hybrid plate vectorisation with bounded VLM choices',
    spec: {
      system_prompt: 'Select clean, editable vector candidates.',
      model: 'claude-haiku',
      priority: 'normal',
      budgets: { max_turns: 15, max_tokens_in: 500_000, max_cost_usd: 2.5, overflow_stub_floor: 200 },
      criteria: ['SVG renders cleanly', 'No raster embedding'],
    },
    digest: 'a'.repeat(64),
    created: '2026-11-29T10:00:00Z',
  },
  {
    id: 1,
    name: 'vectorise',
    version: 1,
    description: '',
    spec: {
      system_prompt: 'Pick the best curve.',
      model: 'claude-haiku',
      priority: 'low',
      budgets: { max_turns: 10, max_tokens_in: 500_000, max_cost_usd: 1.0, overflow_stub_floor: 200 },
      criteria: [],
    },
    digest: 'b'.repeat(64),
    created: '2026-11-28T18:00:00Z',
  },
]

export const initialRuns: RunSummary[] = [
  {
    id: 3,
    template_name: 'vectorise',
    template_version: 2,
    status: 'waiting_llm',
    priority: 'normal',
    model: 'claude-haiku',
    resolved_model: 'claude-haiku-4-5-20251001',
    pending_llm_job_id: 412,
    parent_run_id: null,
    pipeline_run_id: 1,
    stage_name: 'choose',
    turns: 2,
    tokens_in: 6200,
    tokens_out: 480,
    cache_read: 4000,
    cache_write: 1200,
    cost_usd: 0.0042,
    outcome: null,
    created: '2026-11-29T12:15:00Z',
    updated: '2026-11-29T12:16:00Z',
  },
  {
    id: 2,
    template_name: 'vectorise',
    template_version: 2,
    status: 'done',
    priority: 'high',
    model: 'claude-haiku',
    resolved_model: 'claude-haiku-4-5-20251001',
    pending_llm_job_id: null,
    parent_run_id: null,
    pipeline_run_id: null,
    stage_name: null,
    turns: 4,
    tokens_in: 14_200,
    tokens_out: 1120,
    cache_read: 10_000,
    cache_write: 2000,
    cost_usd: 0.0115,
    outcome: { status: 'done', summary: 'Reconstructed 118 paths cleanly.' },
    created: '2026-11-29T11:30:00Z',
    updated: '2026-11-29T11:31:00Z',
  },
  {
    id: 1,
    template_name: 'adhoc',
    template_version: 1,
    status: 'failed',
    priority: 'low',
    model: 'claude-opus',
    resolved_model: null,
    pending_llm_job_id: null,
    parent_run_id: null,
    pipeline_run_id: null,
    stage_name: null,
    turns: 1,
    tokens_in: 2000,
    tokens_out: 0,
    cache_read: 0,
    cache_write: 0,
    cost_usd: 0.03,
    outcome: { error: 'over budget' },
    created: '2026-11-29T09:00:00Z',
    updated: '2026-11-29T09:00:30Z',
  },
]

export const initialEvents: Record<number, EventRecord[]> = {
  2: [
    {
      id: 1,
      run_id: 2,
      seq: 1,
      kind: 'run_started',
      payload: { model: 'claude-haiku', priority: 'high', template: 'vectorise' },
      created: '2026-11-29T11:30:00Z',
    },
    {
      id: 2,
      run_id: 2,
      seq: 2,
      kind: 'tool_result',
      payload: { name: 'inspect', is_error: false, image_refs: ['c'.repeat(64)] },
      created: '2026-11-29T11:30:10Z',
    },
    {
      id: 3,
      run_id: 2,
      seq: 3,
      kind: 'run_finished',
      payload: { status: 'done' },
      created: '2026-11-29T11:31:00Z',
    },
  ],
  3: [
    {
      id: 4,
      run_id: 3,
      seq: 1,
      kind: 'llm_submitted',
      payload: { job_id: 412, priority: 'normal' },
      created: '2026-11-29T12:15:05Z',
    },
  ],
}

export const systemStatus: SystemStatus = {
  version: '0.1.0',
  commit: '772dc27abcdef1234',
  started_at: '2026-11-29T08:00:00Z',
  python: '3.13.18',
  platform: 'Linux 6.18',
  runs: initialRuns.length,
  templates: initialTemplates.length,
  artifacts: 4,
  home_bytes: 2_400_000,
  services: [],
  folders: [
    {
      name: 'home',
      path: '/home/ada/.strata-agent',
      exists: true,
      total_bytes: 512_000_000_000,
      free_bytes: 210_400_000_000,
    },
  ],
}

export const systemNearlyFull: SystemStatus = {
  ...systemStatus,
  folders: [
    {
      name: 'home',
      path: '/home/ada/.strata-agent',
      exists: true,
      total_bytes: 512_000_000_000,
      free_bytes: 18_000_000_000,
    },
  ],
}
