import type { Meta, StoryObj } from '@storybook/react-vite'
import { HttpResponse, http } from 'msw'
import { vectorGateFixture, vectorItemsEmpty } from '../src/mocks/handlers'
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

export const AwaitingApproval: Story = {
  render: () => <AppAt route="/vectorise/1" />,
  beforeEach: ({ msw }) => msw.use(http.get('*/api/vectorise/items/1/gates', () => HttpResponse.json([vectorGateFixture('open')]))),
}
