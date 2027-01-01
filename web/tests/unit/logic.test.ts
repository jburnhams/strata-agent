import { describe, expect, it } from 'vite-plus/test'
import { statusTone, templateNameProblem } from '../../src/api'
import { initialRuns, systemStatus } from '../../src/mocks/fixtures'
import { describeListCost } from '../../src/screens/RunDetailScreen'
import { describeRuns } from '../../src/screens/RunsScreen'
import { describeDisk, homeDisk, ofSize } from '../../src/screens/SystemScreen'

describe('api helpers', () => {
  it('maps run statuses to Strata tones', () => {
    expect(statusTone('done')).toBe('success')
    expect(statusTone('promoted')).toBe('success')
    expect(statusTone('failed')).toBe('danger')
    expect(statusTone('blocked')).toBe('danger')
    expect(statusTone('rejected')).toBe('danger')
    expect(statusTone('waiting_llm')).toBe('warning')
    expect(statusTone('waiting_tool')).toBe('warning')
    expect(statusTone('waiting_human')).toBe('warning')
    expect(statusTone('budget_exhausted')).toBe('warning')
    expect(statusTone('queued')).toBe('neutral')
  })

  it('validates template names', () => {
    expect(templateNameProblem('   ')).toBe('Enter a template name.')
    expect(templateNameProblem('vectorise')).toBeUndefined()
    expect(templateNameProblem('x'.repeat(121))).toContain('at most 120 characters')
  })
})

describe('runs summary', () => {
  it('summarises empty and non-empty run lists', () => {
    expect(describeRuns([])).toMatch(/No runs recorded yet/)
    expect(describeRuns(initialRuns)).toMatch(/3\s+runs, 1 parked on strata-models batches/)
  })
})

describe('system disk helpers', () => {
  it('formats disk usage and threshold states', () => {
    expect(ofSize(301_600_000_000, 512_000_000_000)).toMatch(/of 512\s+GB/)
    expect(homeDisk({ ...systemStatus, folders: [] })).toBeUndefined()
    expect(describeDisk({ ...systemStatus, folders: [] }, false)).toBe('The server is not answering.')
    const filling = {
      ...systemStatus,
      folders: [{ name: 'home', path: '/x', exists: true, total_bytes: 100, free_bytes: 15 }],
    }
    expect(describeDisk(filling, true)).toMatch(/Nothing needs doing yet/)
    expect(describeDisk(filling, false)).toMatch(/When last read/)
  })
})

describe('describeListCost', () => {
  it('says which requests had no price rather than showing them as free', () => {
    expect(describeListCost({ list_cost_usd: 0.05, unpriced_requests: 0 })).toContain('0.0500')
    expect(describeListCost({ list_cost_usd: 0, unpriced_requests: 1 })).toBe('1 unpriced request')
    expect(describeListCost({ list_cost_usd: 0.05, unpriced_requests: 2 })).toMatch(/0\.0500 \+ 2 unpriced requests/)
  })
})
