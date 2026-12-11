import type { Meta, StoryObj } from '@storybook/react-vite'
import {
  approvalFixture,
  channelFixture,
  mock,
  questionFixture,
  runsEmpty,
  runsError,
  runsSlow,
  spinoffFixture,
} from '../src/mocks/handlers'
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

// A run parked on a question, as the questions and the run read in the shared mock store.
export const WaitingForAnAnswer: Story = {
  render: () => <AppAt route="/runs/3" />,
  beforeEach: () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [questionFixture(3)]
  },
}
export const QuestionAnswered: Story = {
  render: () => <AppAt route="/runs/3" />,
  beforeEach: () => {
    mock.questions[3] = [questionFixture(3, 'resolved')]
  },
}
export const WaitingForApproval: Story = {
  render: () => <AppAt route="/runs/3" />,
  beforeEach: () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [approvalFixture(3)]
  },
}
export const WaitingOnAChannel: Story = {
  render: () => <AppAt route="/runs/3" />,
  beforeEach: () => {
    mock.runs = mock.runs.map(r => (r.id === 3 ? { ...r, status: 'waiting_human' } : r))
    mock.questions[3] = [channelFixture(3)]
  },
}

// A run that finished and proposed work outside its scope: one waits on an approval, one a rule stopped.
export const ProposedWork: Story = {
  render: () => <AppAt route="/runs/2" />,
  beforeEach: () => {
    mock.spinoffs[2] = [spinoffFixture(2), { ...spinoffFixture(2, 'declined'), id: 2, title: 'Rewrite the changelog' }]
  },
}
export const ProposedWorkStarted: Story = {
  render: () => <AppAt route="/runs/2" />,
  beforeEach: () => {
    mock.spinoffs[2] = [spinoffFixture(2, 'started')]
  },
}
