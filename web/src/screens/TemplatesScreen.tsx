// The one question: "Which versioned agent templates are saved, and how do I add one?"
import { useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import {
  AsyncButton,
  type Column,
  DataTable,
  DataView,
  EmptyState,
  Field,
  format,
  Input,
  PageHeader,
  RowAction,
  TableSkeleton,
  UndoBar,
  useAsyncAction,
  useLoad,
  useUndoable,
} from 'strata-react'
import { api, keys, type TemplateRecord, templateNameProblem } from '../api'

export function TemplatesScreen() {
  const queryClient = useQueryClient()
  const load = useLoad({ queryKey: keys.templates, queryFn: () => api.get('/api/templates') })
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [systemPrompt, setSystemPrompt] = useState('')
  const remove = useUndoable()

  const scheduleRemove = (tpl: TemplateRecord) => {
    remove.schedule({
      id: String(tpl.id),
      message: `Removed ${tpl.name}@${tpl.version}.`,
      failure: `${tpl.name}@${tpl.version} is back: the removal did not go through.`,
      commit: async () => {
        await api.delete('/api/templates/{template_id}', { path: { template_id: tpl.id } })
        await queryClient.invalidateQueries({ queryKey: keys.templates })
        await queryClient.invalidateQueries({ queryKey: keys.system })
      },
    })
  }

  const create = useAsyncAction(
    async () => {
      await api.post('/api/templates', {
        json: {
          name: name.trim(),
          description: description.trim(),
          system_prompt: systemPrompt.trim(),
          max_turns: 20,
          max_cost_usd: 5.0,
        },
      })
      setName('')
      setDescription('')
      setSystemPrompt('')
      await queryClient.invalidateQueries({ queryKey: keys.templates })
      await queryClient.invalidateQueries({ queryKey: keys.system })
    },
    {
      validate: () => ({
        name: templateNameProblem(name),
      }),
    },
  )

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void create.run()
  }

  const columns: Column<TemplateRecord>[] = [
    { key: 'name', header: 'Template', value: t => t.name, cell: t => `${t.name}@${t.version}` },
    { key: 'model', header: 'Model', value: t => t.spec.model, cell: t => <span className="font-mono">{t.spec.model}</span> },
    { key: 'priority', header: 'Priority', value: t => t.spec.priority },
    { key: 'description', header: 'Description', value: t => t.description || null },
    { key: 'created', header: 'Saved', value: t => t.created, cell: t => format.dateTime(t.created) },
    {
      key: 'actions',
      header: 'Actions',
      hideHeader: true,
      cell: t => <RowAction label="Remove" subject={`${t.name}@${t.version}`} onClick={() => scheduleRemove(t)} />,
    },
  ]

  const visible = load.status === 'ready' ? load.data.filter(t => !remove.isRemoved(String(t.id))) : []

  return (
    <>
      <PageHeader title="Templates" scope="Immutable, versioned agent specs pinned by digest" />

      <form onSubmit={onSubmit} noValidate className="grid max-w-2xl gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Template name" error={create.fieldErrors.name}>
            <Input
              value={name}
              placeholder="vectorise"
              onChange={e => {
                setName(e.target.value)
                create.clearFieldError('name')
              }}
            />
          </Field>
          <Field label="Description">
            <Input value={description} placeholder="Bounded VLM plate vectoriser" onChange={e => setDescription(e.target.value)} />
          </Field>
        </div>
        <Field label="System prompt">
          <Input value={systemPrompt} placeholder="Select clean, editable candidates." onChange={e => setSystemPrompt(e.target.value)} />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <AsyncButton
            type="submit"
            variant="default"
            phase={create.phase}
            error={create.error}
            labels={{ idle: 'Save template', pending: 'Saving…', done: 'Saved' }}
          />
          {create.phase === 'error' && <p className="type-body-sm text-danger">{create.error}</p>}
        </div>
      </form>

      <DataView
        state={load}
        isEmpty={rows => rows.filter(t => !remove.isRemoved(String(t.id))).length === 0}
        skeleton={<TableSkeleton columns={5} rows={4} />}
        empty={<EmptyState title="No templates saved">Save a versioned template above to pin prompts and budgets.</EmptyState>}
      >
        {() => <DataTable caption="Saved templates" rows={visible} rowKey={t => String(t.id)} columns={columns} sortParam="sort" />}
      </DataView>

      <UndoBar undoable={remove} />
    </>
  )
}
