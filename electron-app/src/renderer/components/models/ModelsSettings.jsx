import React, { useEffect, useState } from 'react'
import { Plus } from '@phosphor-icons/react'
import {
  addAlias,
  getCatalog,
  modelChoices,
  modelLabel,
  moveAlias,
  removeAlias,
  removeLeftovers,
  removeProvider,
  setDefault,
  setDefaultThinking,
  setSecurity,
  setTasks,
} from '../../api/models'
import { useModels } from '../../hooks/useModels'
import { Alert, Field, Segmented, Setting, Tile } from '../ui'
import SetupWizard from './SetupWizard'
import { LEVELS } from './ThinkTile'
import { locationField } from './locations'
import {
  AliasRow,
  Leftovers,
  ModelSelect,
  NewAlias,
  PresenceCheck,
  ProviderRow,
  TestMessage,
} from './ModelsSettingsParts'
import { Muted, Problem } from './ui'

const JOB_WORDS = {
  chat: 'Chats and voice',
  triage: 'Sorting incoming events',
  subagent: 'Helpers',
  compaction: 'Summaries of long chats',
  tier_light: 'Automatic choice, light work',
  tier_standard: 'Automatic choice, normal work',
  tier_heavy: 'Automatic choice, heavy work',
}

// Settings → Models: everything models.toml says, changeable in place. Every
// change sends the revision this screen read; if the file changed meanwhile (the
// CLI, another window, a hand edit) the daemon refuses it and the screen reloads
// rather than overwrite what someone else wrote.
export default function ModelsSettings() {
  const { status, error, refresh } = useModels()
  const [wizard, setWizard] = useState(null) // 'setup' | 'add'
  const [notice, setNotice] = useState('')

  const [places, setPlaces] = useState(null) // where a Google model can run
  useEffect(() => {
    getCatalog()
      .then((catalog) => setPlaces(locationField(catalog)))
      .catch(() => {}) // the rest of the page works without it
  }, [])

  async function change(fn, done) {
    setNotice('')
    try {
      await fn()
      if (done) setNotice(done)
    } catch (e) {
      setNotice(
        e.status === 409
          ? 'The model file changed elsewhere, so this page reloaded. Try again.'
          : e.message,
      )
      if (e.status === 409) refresh()
    }
  }

  if (error && !status) return <Problem>Could not read the models: {error.message}</Problem>
  if (!status) return <Muted>Loading</Muted>

  const wizardView = wizard && (
    <SetupWizard
      status={status}
      mode={wizard}
      onDone={() => {
        setWizard(null)
        refresh()
      }}
      onClose={() => setWizard(null)}
    />
  )

  if (!status.configured) {
    return (
      <>
        {wizardView}
        <Setting title="Models" about="Set one up to pick a model for each job and each chat.">
          {status.problem ? (
            <Alert title={status.problem}>Fix it in {status.path}, or set up again.</Alert>
          ) : (
            <p className="settings__note">No models are set up yet.</p>
          )}
          <div>
            <Tile variant="primary" size="s" onClick={() => setWizard('setup')}>
              Set up models
            </Tile>
          </div>
        </Setting>
      </>
    )
  }

  const choices = modelChoices(status)
  const rev = status.revision
  return (
    <>
      {wizardView}
      {notice && <p className="settings__note">{notice}</p>}
      {status.secrets_missing.map((s) => (
        <Alert key={s.reference} title={`${s.reference}: ${s.problem}`}>
          {s.fix}
        </Alert>
      ))}
      <Setting
        title="Thinking in new chats"
        about="How hard a model thinks before it answers. Each chat can change it for itself."
      >
        <Segmented
          label="Thinking in new chats"
          options={LEVELS.map(({ id, name }) => ({ value: id, label: name }))}
          value={status.thinking}
          onChange={(level) => change(() => setDefaultThinking(rev, level).then(refresh))}
        />
      </Setting>
      <Setting title="Default model" about="Used for every new chat.">
        <Field label="Model">
          <ModelSelect
            label="Default model"
            value={status.default}
            choices={choices}
            onChange={(ref) =>
              change(() => setDefault(rev, ref), `${modelLabel(ref)} is now your default.`)
            }
          />
        </Field>
      </Setting>

      <Setting title="Each job" about="Small background jobs can use a cheaper model.">
        {status.tasks.map((t) => (
          <Field key={t.name} label={JOB_WORDS[t.name] || t.label} title={t.name}>
            <ModelSelect
              label={JOB_WORDS[t.name] || t.label}
              value={t.follows_default ? '' : t.reference}
              choices={choices}
              followLabel="Use my default"
              onChange={(ref) =>
                change(
                  () => setTasks(rev, [t.name], ref || null),
                  `${JOB_WORDS[t.name] || t.label} now uses ${ref ? modelLabel(ref) : 'your default'}.`,
                )
              }
            />
          </Field>
        ))}
      </Setting>

      <Setting title="Connections" about="The services your models come from.">
        {status.providers.map((p) => (
          <ProviderRow
            key={p.name}
            provider={p}
            onRemove={() => change(() => removeProvider(rev, p.name), `${p.name} removed.`)}
          />
        ))}
        <div>
          <Tile size="s" onClick={() => setWizard('add')}>
            <Plus aria-hidden />
            Add a connection
          </Tile>
        </div>
      </Setting>

      <Setting title="Model names" about="Short names for the models you use.">
        {status.models.map((m) => (
          <AliasRow
            key={`${m.name} ${m.settings.location || ''}`}
            model={m}
            provider={status.providers.find((p) => p.name === m.provider)}
            field={places}
            onMove={(to) => change(() => moveAlias(rev, m.name, to), `${m.name} moved.`)}
            onRemove={() => change(() => removeAlias(rev, m.name), `${m.name} removed.`)}
          />
        ))}
        <NewAlias
          providers={status.providers}
          field={places}
          onAdd={(alias) => change(() => addAlias(rev, alias), `${alias.name} added.`)}
        />
      </Setting>

      <PresenceCheck
        presence={status.presence}
        onChange={(required) =>
          change(
            () => setSecurity(rev, required),
            required ? 'Changing a key now asks first.' : 'Changing a key no longer asks.',
          )
        }
      />

      <TestMessage choices={choices} />
      <Leftovers
        leftovers={status.leftovers}
        onRemove={(names) =>
          change(
            async () => {
              await removeLeftovers(names)
              await refresh()
            },
            `${names.join(', ')} removed.`,
          )
        }
      />

      <Setting title="Your model file" about="Everything above is kept here.">
        <code className="settings__mono">{status.path}</code>
      </Setting>
    </>
  )
}
