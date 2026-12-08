import type { Meta, StoryObj } from '@storybook/react-vite'
import { benchEmpty } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Benchmark',
  render: () => <AppAt route="/bench" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(benchEmpty) }
export const Run: Story = { render: () => <AppAt route="/bench/1" /> }
