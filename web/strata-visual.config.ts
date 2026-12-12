// The visual suite, run by strata-react's own runner (`strata-visual`, from strata-react/visual):
// Playwright Chromium screenshots, light and dark, compared with committed baselines in
// tests/visual/baselines/ by pixelmatch.
import { defineVisualConfig } from 'strata-react/visual'
import { handlers } from './src/mocks/handlers'

export default defineVisualConfig({
  // "4 minutes ago" on the Reviews page is read from the clock: fixed, a shot is the same on every run (just after the fixtures' last review).
  time: '2026-12-12T12:10:00Z',
  storybook: 'storybook-static',
  app: {
    dir: 'dist-visual',
    handlers,
    viewports: ['wide', 'phone'],
    routes: [
      {
        name: 'runs',
        path: '/',
        states: {
          ready: [],
          removed: {
            setup: async page => {
              await page.getByRole('button', { name: 'Remove run #3' }).click()
              await page.getByRole('button', { name: 'Undo' }).waitFor()
            },
          },
          invalid: {
            setup: async page => {
              await page.getByRole('button', { name: 'Queue run' }).click()
              await page.getByText('Enter a task prompt for the run.').waitFor()
            },
          },
        },
      },
      { name: 'run-detail', path: '/runs/2' },
      { name: 'vectorise', path: '/vectorise' },
      { name: 'vectorise-detail', path: '/vectorise/1' },
      { name: 'bench', path: '/bench' },
      { name: 'bench-detail', path: '/bench/1' },
      { name: 'reviews', path: '/reviews' },
      { name: 'problems', path: '/problems' },
      { name: 'learnings', path: '/learnings' },
      { name: 'templates', path: '/templates' },
      { name: 'system', path: '/system' },
      { name: 'settings', path: '/settings', states: { general: [], appearance: { path: '/settings?tab=appearance' } } },
    ],
  },
})
