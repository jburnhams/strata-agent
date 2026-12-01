import type { Meta, StoryObj } from '@storybook/react-vite'
import { problemsEmpty } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Problems',
  render: () => <AppAt route="/problems" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(problemsEmpty) }
