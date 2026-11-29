import { HttpResponse, http } from 'msw'
import { describe, expect, it } from 'vite-plus/test'
import { templatesEmpty, templatesError } from '../../src/mocks/handlers'
import { openApp, screen, waitFor } from '../utils/render'
import { mock, server } from '../utils/server'

describe('Templates', () => {
  it('lists templates, saves a new version, and removes one', async () => {
    const { user } = openApp('/templates')
    expect(await screen.findByText('vectorise@2')).toBeInTheDocument()

    // Validation on blank name
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    const nameInput = screen.getByRole('textbox', { name: 'Template name' })
    expect(nameInput).toBeInvalid()

    await user.type(nameInput, 'vectorise')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Third version')
    await user.type(screen.getByRole('textbox', { name: 'System prompt' }), 'Prefer arcs.')
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    expect(await screen.findByText('vectorise@3')).toBeInTheDocument()

    // Remove #3, then schedule #1 so #3 commits immediately while MSW still has it, then Undo #1
    await user.click(screen.getByRole('button', { name: 'Remove vectorise@3' }))
    await user.click(screen.getByRole('button', { name: 'Remove vectorise@1' }))
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(mock.templates.find(t => t.version === 3)).toBeUndefined())
    expect(screen.getByText('vectorise@1')).toBeInTheDocument()
  })

  it('shows server refusal when saving fails', async () => {
    server.use(http.post('*/api/templates', () => HttpResponse.json({ detail: 'bad template', payload: null }, { status: 400 })))
    const { user } = openApp('/templates')
    await screen.findByText('vectorise@2')
    await user.type(screen.getByRole('textbox', { name: 'Template name' }), 'bad')
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    expect(await screen.findByText(/bad template/, { selector: 'p' })).toBeInTheDocument()
  })

  it('shows empty state when no templates exist', async () => {
    server.use(templatesEmpty)
    openApp('/templates')
    expect(await screen.findByText('No templates saved')).toBeInTheDocument()
  })

  it('shows error state when templates cannot be loaded', async () => {
    server.use(templatesError)
    openApp('/templates')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server could not answer (503)')
  })
})
