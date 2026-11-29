import type { Meta, StoryObj } from '@storybook/react-vite'
import { templatesEmpty, templatesError } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Templates',
  render: () => <AppAt route="/templates" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(templatesEmpty) }
export const ServerError: Story = { beforeEach: ({ msw }) => msw.use(templatesError) }
