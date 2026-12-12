import type { Meta, StoryObj } from '@storybook/react-vite'
import { http, HttpResponse } from 'msw'
import { AppAt } from './app-at'

const meta = {
  title: 'Screens/Reviews',
  render: () => <AppAt route="/reviews" />,
  tags: ['visual-wide'],
} satisfies Meta
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {}
export const Empty: Story = {
  beforeEach: ({ msw }) =>
    msw.use(
      http.get('*/api/reviews', () => HttpResponse.json({ items: [], next: null, total: 0 })),
      http.get('*/api/reviews/summary', () => HttpResponse.json({ total: 0, by_status: [], repos: [] })),
    ),
}
