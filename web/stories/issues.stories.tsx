import type { Meta, StoryObj } from '@storybook/react-vite'
import { clustersEmpty } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Issues',
  render: () => <AppAt route="/issues" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(clustersEmpty) }
