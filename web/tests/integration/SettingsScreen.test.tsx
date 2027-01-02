import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { saveSettingsFails, settingsError } from '../../src/mocks/handlers'
import { openApp, screen, waitFor } from '../utils/render'
import { mock, server } from '../utils/server'

describe('Settings', () => {
  it('starts the form from what the server holds and saves a change', async () => {
    const { user } = openApp('/settings')
    const urlInput = await screen.findByRole('textbox', { name: 'strata-models URL' })
    const modelInput = screen.getByRole('textbox', { name: 'Default model or role' })
    expect(urlInput).toHaveValue('http://127.0.0.1:8366')
    expect(modelInput).toHaveValue('claude-haiku')
    expect(screen.getByRole('radio', { name: /^Normal/ })).toBeChecked()

    await user.clear(urlInput)
    await user.type(urlInput, 'http://127.0.0.1:9000')
    await user.clear(modelInput)
    await user.type(modelInput, 'claude-opus')
    await user.click(screen.getByRole('radio', { name: /^High/ }))
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('Saved', { selector: '[role=status]' })).toBeInTheDocument()
    expect(mock.settings).toEqual({
      models_url: 'http://127.0.0.1:9000',
      llm_backend: 'strata-models',
      review_llm_backend: '',
      acp_models: '*=google-ai-plan/gemini-helium',
      acp_google_plan: 'Google AI Pro',
      acp_list_prices:
        'haiku=claude-haiku-5-5-api,sonnet=claude-sonnet-5-5-api,opus=claude-opus-5-5-api,gemini-3.8-flash=gemini-3.8-flash-api,gemini-4-hydrogen=gemini-4-hydrogen-api,gemini-4-neon=gemini-4-neon-api',
      acp_command: 'opencode',
      acp_agy_command: 'agy',
      acp_claude_command: 'claude-agent-acp',
      acp_codex_command: 'codex-acp',
      acp_groups: 'acp-small=small-fast',
      acp_reserve_percent: '10',
      acp_explore_percent: '2',
      cache_retention: 'claude-*=300',
      acp_concurrency: '',
      service_url: 'http://127.0.0.1:8360',
      worker_parallel: '1',
      worker_review_command: '',
      default_model: 'claude-opus',
      default_priority: 'high',
      review_repos: [],
      diagram_model: 'ember',
      diagram_judge_model: 'nemotron',
      diagram_retrospective_model: 'ember',
      diagram_font: '',
      etch_url: 'http://127.0.0.1:8376',
      etch_one_reply_author: 'acp-sonnet-low',
      sandbox_runner: 'auto',
      redraw_model: 'claude-haiku',
      redraw_judge_model: 'gemini-flash',
      story_model: 'ember',
      story_judge_model: 'iceman',
      story_sanity_model: 'gemini-flash',
      lesson_model: 'ember',
      lesson_judge_model: 'iceman',
      lesson_sanity_model: 'gemini-flash',
      round_review_model: 'muse-ember',
      round_review_solver_model: 'gemini-flash',
      retrospective_model: 'gemini-3.8-flash-api',
      cluster_reports: 'true',
      review_retrospect: 'true',
      review_retrospect_model: 'free:muse-ember-1.1-api',
      review_retrospect_per_day: '30',
      review_retrospect_random: '3',
      cluster_similarity: '0.85',
      cluster_merge_similarity: '0.8',
      cluster_title_model: 'claude-haiku-5-5-api',
      authoring_model: 'sonnet',
      model_kit_dir: '',
      model_site_dir: '',
      model_sandbox: 'monty|eryx',
      round_spec_review_model: 'haiku',
      round_spec_review_solver_model: 'nemotron',
      round_spec_sanity_model: 'gemini-flash',
      authoring_flashtap_dir: '~/code/github/flashtap',
      authoring_code_mode: 'off|python',
      authoring_report_problem_share: '15',
      review_llm_timeout: '1800',
      stranded_after_s: '3600',
      review_model: 'claude-haiku',
      review_post: 'false',
      review_settle: '120',
      review_diff_format: 'numbered',
      review_since: '',
      review_details_url: '',
      review_passes: '1',
      review_profile: 'normal',
      review_profile_weights: '75,25',
      review_max_comments: '15',
      review_large: 'true',
      review_large_max_comments: 'none',
      review_report_findings: 'false',
      review_tool_reveal: '',
      review_tool_shares: '',
      review_sandbox_runner: '',
      review_context_limits: '',
      review_context_restarts: '0|1',
      review_context_route: 'false',
      review_split_chars: '0',
      review_data_model: 'small',
      github_gateway_url: '',
      review_workers: '12',
      review_auto_large: 'false',
      review_auto_followup: 'false',
      review_effort_free: 'medium',
      review_effort_paid: 'low',
      review_requested_model: 'free',
    })
  })

  it('validates empty fields before saving and clears errors on edit', async () => {
    const { user } = openApp('/settings')
    const urlInput = await screen.findByRole('textbox', { name: 'strata-models URL' })
    const modelInput = screen.getByRole('textbox', { name: 'Default model or role' })
    await user.clear(urlInput)
    await user.clear(modelInput)
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(urlInput).toBeInvalid()
    expect(modelInput).toBeInvalid()
    await user.type(urlInput, 'http://127.0.0.1:8366')
    await user.type(modelInput, 'claude-haiku')
    expect(urlInput).not.toBeInvalid()
    expect(modelInput).not.toBeInvalid()
  })

  it('says why the server refused a change', async () => {
    server.use(http.put('*/api/settings', () => HttpResponse.json({ detail: 'models_url: invalid', payload: null }, { status: 400 })))
    const { user } = openApp('/settings')
    await user.click(await screen.findByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/models_url: invalid/, { selector: 'p' })).toBeInTheDocument()
  })

  it('says when saving settings fails', async () => {
    server.use(saveSettingsFails)
    const { user } = openApp('/settings')
    await user.click(await screen.findByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/The server could not answer \(503\)/, { selector: 'p' })).toBeInTheDocument()
  })

  it('keeps the tab in the URL and switches colour scheme', async () => {
    const { user, router } = openApp('/settings')
    await user.click(screen.getByRole('tab', { name: 'Appearance' }))
    expect(router.state.location.search).toBe('?tab=appearance')
    await user.click(screen.getByRole('radio', { name: 'Dark' }))
    await waitFor(() => expect(document.documentElement).toHaveClass('dark'))
  })

  it('reports when settings fail to load', async () => {
    server.use(settingsError)
    openApp('/settings')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })
})
