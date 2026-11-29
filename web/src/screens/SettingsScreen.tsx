// The one question: "How is strata-agent connected to strata-models, and what are its defaults?"
import { useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import {
  AsyncButton,
  ChoiceGroup,
  ColorSchemeChoice,
  DataView,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Skeleton,
  Tabs,
  useAsyncAction,
  useLoad,
} from 'strata-react'
import { api, keys, type Priority, priorities, type Settings } from '../api'

const tabs = [
  { value: 'general', label: 'General' },
  { value: 'appearance', label: 'Appearance' },
]

export function SettingsScreen() {
  return (
    <>
      <PageHeader title="Settings" scope="Saved on this computer, for every browser that opens strata-agent" />
      <Tabs param="tab" items={tabs} label="Settings">
        {tab => (tab === 'appearance' ? <Appearance /> : <General />)}
      </Tabs>
    </>
  )
}

function General() {
  const load = useLoad({ queryKey: keys.settings, queryFn: () => api.get('/api/settings') })
  return (
    <DataView
      state={load}
      isEmpty={() => false}
      skeleton={<FormSkeleton />}
      empty={<EmptyState title="No settings">The server sent none.</EmptyState>}
    >
      {s => <SettingsForm current={s} />}
    </DataView>
  )
}

function FormSkeleton() {
  return (
    <div className="grid max-w-xl gap-6" aria-hidden>
      <Skeleton className="h-(--control-h) w-full" />
      <Skeleton className="h-(--control-h) w-full" />
      <Skeleton className="h-(--control-h) w-32" />
    </div>
  )
}

export function SettingsForm({ current }: { current: Settings }) {
  const queryClient = useQueryClient()
  const [modelsUrl, setModelsUrl] = useState(current.models_url)
  const [defaultModel, setDefaultModel] = useState(current.default_model)
  const [priority, setPriority] = useState<Priority>(current.default_priority)

  const save = useAsyncAction(
    async () => {
      await api.put('/api/settings', {
        json: {
          models_url: modelsUrl.trim(),
          default_model: defaultModel.trim(),
          default_priority: priority,
        },
      })
      await queryClient.invalidateQueries({ queryKey: keys.settings })
    },
    {
      validate: () => ({
        modelsUrl: modelsUrl.trim() ? undefined : 'Enter the strata-models service URL.',
        defaultModel: defaultModel.trim() ? undefined : 'Enter a default model or role name.',
      }),
    },
  )

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void save.run()
  }

  return (
    <form onSubmit={onSubmit} noValidate className="grid max-w-xl gap-6">
      <Field label="strata-models URL" error={save.fieldErrors.modelsUrl}>
        <Input
          value={modelsUrl}
          onChange={e => {
            setModelsUrl(e.target.value)
            save.clearFieldError('modelsUrl')
          }}
          autoComplete="off"
        />
      </Field>
      <Field label="Default model or role" error={save.fieldErrors.defaultModel}>
        <Input
          value={defaultModel}
          onChange={e => {
            setDefaultModel(e.target.value)
            save.clearFieldError('defaultModel')
          }}
          autoComplete="off"
        />
      </Field>
      <ChoiceGroup
        legend="Default run priority"
        name="default_priority"
        value={priority}
        onChange={v => setPriority(v as Priority)}
        choices={priorities}
      />
      <div className="flex flex-wrap items-center gap-3">
        <AsyncButton
          type="submit"
          variant="default"
          phase={save.phase}
          error={save.error}
          labels={{ idle: 'Save settings', pending: 'Saving…', done: 'Saved' }}
        />
        {save.phase === 'error' && <p className="type-body-sm text-danger">{save.error} The settings were not changed.</p>}
      </div>
    </form>
  )
}

function Appearance() {
  return (
    <div className="grid max-w-xl gap-3">
      <ColorSchemeChoice legend="Colour scheme" />
      <p className="type-body-sm text-muted-foreground">Kept in this browser only.</p>
    </div>
  )
}
