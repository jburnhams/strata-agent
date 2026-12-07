import type { Meta, StoryObj } from '@storybook/react-vite'
import { mock, vectorGateFixture, vectorItemsEmpty } from '../src/mocks/handlers'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Vectorise',
  render: () => <AppAt route="/vectorise" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = { beforeEach: ({ msw }) => msw.use(vectorItemsEmpty) }
export const Detail: Story = { render: () => <AppAt route="/vectorise/1" /> }

// The gate lives in the shared mock store, so approve and reject can find it and a refresh shows the new state.
export const AwaitingApproval: Story = {
  render: () => <AppAt route="/vectorise/1" />,
  beforeEach: () => {
    mock.vectorGates[1] = [vectorGateFixture('open')]
  },
}
