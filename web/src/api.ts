// The server's endpoints, typed from the server itself. `./strata-agent openapi` writes web/openapi.json from the
// FastAPI routes, and `npm run api-types` turns it into api.generated.ts, which is committed and never edited.
import { createTypedApi } from 'strata-react'
import type { paths, Schema } from './api.generated'

export type Settings = Schema<'StrataAgentSettings'>
export type Priority = Settings['default_priority']
export type RunSummary = Schema<'RunSummary'>
export type RunPage = Schema<'Page_RunSummary_'>
export type EventRecord = Schema<'EventRecord'>
export type TemplateRecord = Schema<'TemplateRecord'>
export type ArtifactRef = Schema<'ArtifactRef'>
export type BackendInfo = Schema<'BackendInfo'>
export type VectorItemSummary = Schema<'VectorItemSummary'>
export type VectorCandidateRecord = Schema<'VectorCandidateRecord'>
export type VectorItemDetail = Schema<'VectorItemDetail'>
export type AgentArmResult = Schema<'AgentArmResult'>
export type ProblemReportOut = Schema<'ProblemReportOut'>
export type ClusterOut = Schema<'ClusterOut'>
export type StrandedRun = Schema<'StrandedRun'>
export type ProblemStatus = Schema<'ProblemReportUpdateIn'>['status']
export type LearningCandidateOut = Schema<'LearningCandidateOut'>
export type LearningStatus = Schema<'LearningStatusUpdateIn'>['status']
export type RunDigest = Schema<'RunDigest'>
export type ClarifyRecord = Schema<'ClarifyRecord'>
export type SpinoffRecord = Schema<'SpinoffRecord'>
export type BenchRunSummary = Schema<'BenchRunSummary'>
export type BenchRunDetail = Schema<'BenchRunDetail'>
export type BenchPrResult = Schema<'BenchPrResult'>
export type BenchFinding = Schema<'BenchFinding'>
export type BenchGolden = Schema<'BenchGolden'>
export type BenchGroup = Schema<'BenchGroup'>
export type Folder = Schema<'Folder'>
export type ReviewItem = Schema<'ReviewItem'>
export type ReviewSummary = Schema<'ReviewSummary'>
export type ArmRow = Schema<'ArmRow'>
export type RoundReviewRow = Schema<'RoundReviewRow'>
export type RoundReviewDoc = Schema<'RoundReviewDoc'>
export type RoundView = Schema<'RoundView'>
export type AuthoringRunRow = Schema<'AuthoringRunRow'>
export type AuthoringRunDoc = Schema<'AuthoringRunDoc'>
export type AuthoringVerdictOut = Schema<'VerdictOut'>
export type SystemStatus = Schema<'StrataAgentSystemInfo'>

export const api = createTypedApi<paths>()

/** The query keys the screens share, so a write can invalidate every read it changes. */
export const keys = {
  system: ['system'],
  settings: ['settings'],
  runs: ['runs'],
  strandedRuns: ['runs', 'stranded'] as const,
  run: (id: number) => ['runs', id] as const,
  runEvents: (id: number) => ['runs', id, 'events'] as const,
  runChildren: (id: number) => ['runs', id, 'children'] as const,
  runPictures: (id: number) => ['runs', id, 'pictures'] as const,
  runPlan: (id: number) => ['runs', id, 'plan'] as const,
  runQuestions: (id: number) => ['runs', id, 'questions'] as const,
  runSpinoffs: (id: number) => ['runs', id, 'spinoffs'] as const,
  problems: ['problems'] as const,
  learnings: ['learnings'] as const,
  clusters: (kind: string) => ['clusters', kind] as const,
  templates: ['templates'],
  reviews: ['reviews'] as const,
  reviewsList: (filters: object) => ['reviews', 'list', filters] as const,
  reviewsSummary: (repo: string, q: string, number: string, arm: object) => ['reviews', 'summary', repo, q, number, arm] as const,
  reviewArms: (since: string, bySize: boolean) => ['reviews', 'arms', since, bySize] as const,
  authoring: ['authoring'] as const,
  authoringRun: (id: number) => ['authoring', id] as const,
  roundReviews: ['round-reviews'] as const,
  roundReview: (runId: number) => ['round-reviews', runId] as const,
  bench: ['bench'] as const,
  benchRun: (id: number) => ['bench', id] as const,
  vectoriseBackends: ['vectorise', 'backends'],
  vectoriseItems: ['vectorise', 'items'],
  vectoriseItem: (id: number) => ['vectorise', 'items', id] as const,
} as const

export const priorities: { value: Priority; label: string; detail: string }[] = [
  { value: 'urgent', label: 'Urgent (first)', detail: 'As high, and claimed by a worker before it.' },
  { value: 'high', label: 'High (sync)', detail: 'Immediate call via strata-models /v1/chat/completions.' },
  { value: 'normal', label: 'Normal (batched)', detail: 'Queued for strata-models Batch API (half price).' },
  { value: 'low', label: 'Low (evals)', detail: 'Background batch waves behind normal work.' },
]

export type StatusTone = 'success' | 'warning' | 'danger' | 'neutral'

export function statusTone(status: string): StatusTone {
  if (status === 'done' || status === 'resolved' || status === 'promoted') return 'success'
  if (status === 'failed' || status === 'blocked' || status === 'blocker' || status === 'rejected') return 'danger'
  if (
    status === 'waiting_llm' ||
    status === 'waiting_tool' ||
    status === 'waiting_human' ||
    status === 'budget_exhausted' ||
    status === 'impairment' ||
    status === 'open'
  ) {
    return 'warning'
  }
  return 'neutral'
}

export const limits = { templateName: 120, templateDescription: 500 } as const

export function templateNameProblem(value: string): string | undefined {
  const len = value.trim().length
  if (len === 0) return 'Enter a template name.'
  return len > limits.templateName ? `Use at most ${limits.templateName} characters for the template name; this is ${len}.` : undefined
}
