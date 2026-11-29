import type { Meta, StoryObj } from '@storybook/react-vite'
import { runsEmpty, runsError, runsSlow } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Runs',
  render: () => <AppAt route="/" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(runsEmpty) }
export const Loading: Story = { beforeEach: ({ msw }) => msw.use(runsSlow) }
export const ServerError: Story = { beforeEach: ({ msw }) => msw.use(runsError) }
export const Detail: Story = { render: () => <AppAt route="/runs/2" /> }
