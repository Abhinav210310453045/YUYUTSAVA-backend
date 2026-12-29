import React, { useState } from 'react'
import { modelLabel, providerModels, testModel } from '../../api/models'
import { readableLine } from '../../conversations/readable'
import { Alert, Field, Select, Setting, Tile, Toggle } from '../ui'
import LocationPicker from './LocationPicker'
import { isListed, locationLabel } from './locations'
import { Availability, Muted, Problem, TextInput } from './ui'

// Settings → Models' rows that do something of their own: check a provider,
// name a model, send a (billable) test message.

export function ModelSelect({ label, value, choices, onChange, followLabel }) {
  const options = choices.map((ref) => ({ value: ref, label: modelLabel(ref) }))
  if (followLabel) options.unshift({ value: '', label: followLabel })
  return <Select label={label} value={value ?? ''} onChange={onChange} options={options} />
}

export function ProviderRow({ provider, onRemove }) {
  const [listing, setListing] = useState(null)
  const [busy, setBusy] = useState(false)
  const settings = Object.values(provider.settings).join(', ')
  async function check() {
    setBusy(true)
    setListing(
      await providerModels(provider.name).catch((e) => ({ ok: false, problem: e.message })),
    )
    setBusy(false)
  }
  return (
    <>
      <Field
        label={provider.label || provider.name}
        title={provider.name}
        hint={[settings, provider.login].filter(Boolean).join(', ')}
      >
        <div className="settings__acts">
          <Tile
            size="s"
            disabled={busy}
            onClick={check}
            title="Logs in and lists its models. Free."
          >
            {busy ? 'Checking' : 'Check'}
          </Tile>
          <Tile size="s" onClick={onRemove}>
            Remove
          </Tile>
        </div>
      </Field>
      {listing &&
        (listing.ok ? (
          <div className="models-listing">
            {listing.models.map((m) => (
              <div key={m.id}>
                <Availability value={m.availability} />
                <span className="settings__mono">{m.id}</span>
                {m.note && <Muted style={{ display: 'inline' }}>{m.note}</Muted>}
              </div>
            ))}
          </div>
        ) : (
          <Alert title={listing.problem}>{listing.fix}</Alert>
        ))}
    </>
  )
}

// One named model. A Google one can be moved to another location in place.
export function AliasRow({ model, provider, field, onMove, onRemove }) {
  const own = model.settings.location || ''
  const [location, setLocation] = useState(own)
  const { location: _shown, ...others } = model.settings
  const movable = field && provider?.type === 'vertex'
  const change = (next) => {
    setLocation(next)
    if (next !== own && isListed(field, next)) onMove(next)
  }
  return (
    <Field
      label={model.name}
      hint={[
        model.provider,
        model.id,
        ...Object.entries(movable ? others : model.settings).map(
          ([k, v]) => `${k} ${readableLine(v)}`,
        ),
      ].join(', ')}
    >
      <div className="settings__acts">
        {movable && (
          <LocationPicker
            field={field}
            value={location}
            onChange={change}
            unset={sameAs(field, provider)}
          />
        )}
        {location && location !== own && (
          <Tile size="s" variant="primary" onClick={() => onMove(location)}>
            Move
          </Tile>
        )}
        <Tile size="s" onClick={onRemove}>
          Remove
        </Tile>
      </div>
    </Field>
  )
}

const sameAs = (field, provider) =>
  `Same as ${provider.name}, ${locationLabel(field, provider.settings.location)}`

export function NewAlias({ providers, field, onAdd }) {
  const [name, setName] = useState('')
  const [provider, setProvider] = useState(providers[0]?.name || '')
  const [id, setId] = useState('')
  const [location, setLocation] = useState('')
  const [added, setAdded] = useState(0) // a fresh picker after each
  const chosen = providers.find((p) => p.name === provider)
  const asks = field && chosen?.type === 'vertex'
  return (
    <div className="settings__add">
      <TextInput value={name} onChange={setName} placeholder="Short name" />
      <Select
        label="Connection"
        value={provider}
        onChange={setProvider}
        options={providers.map((p) => p.name)}
      />
      <TextInput value={id} onChange={setId} placeholder="Model ID" />
      {asks && (
        <LocationPicker
          key={added}
          field={field}
          value={location}
          onChange={setLocation}
          unset={sameAs(field, chosen)}
        />
      )}
      <Tile
        size="s"
        disabled={!name || !provider || !id}
        onClick={() => {
          onAdd({ name, provider, id, ...(asks && location ? { location } : {}) })
          setAdded(added + 1)
          setName('')
          setId('')
          setLocation('')
        }}
      >
        Add
      </Tile>
    </div>
  )
}

export function TestMessage({ choices }) {
  const [ref, setRef] = useState(choices[0] || '')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  async function send() {
    setBusy(true)
    setResult(await testModel(ref).catch((e) => ({ ok: false, problem: e.message })))
    setBusy(false)
  }
  return (
    <Setting title="Test a model" about="Sends one short message. Your provider bills for it.">
      <div className="settings__add">
        <ModelSelect label="Model to test" value={ref} choices={choices} onChange={setRef} />
        <Tile size="s" disabled={busy || !ref} onClick={send}>
          {busy ? 'Sending' : 'Send a test'}
        </Tile>
      </div>
      {result &&
        (result.ok ? (
          <p className="settings__note">
            It replied in {result.seconds}s: “{result.reply}”
          </p>
        ) : (
          <Problem>{result.problem}</Problem>
        ))}
    </Setting>
  )
}

// The environment's model variables still set, which models.toml now replaces —
// changing them does nothing, so they're named, and removed from their .env
// files on request. One set elsewhere (the shell) is named for its owner to unset.
export function Leftovers({ leftovers, onRemove }) {
  if (!leftovers?.length) return null
  const removable = leftovers.filter((l) => l.files.length)
  const files = [...new Set(removable.flatMap((l) => l.files))]
  const elsewhere = removable.length < leftovers.length
  return (
    <Setting
      title="Old settings"
      about="These aren’t used any more, now that your models are set up here."
    >
      <Field
        label={leftovers.map((l) => l.name).join(', ')}
        hint={elsewhere ? 'Some are set outside your settings files, so unset them there.' : ''}
        title={files.join(', ')}
      >
        {removable.length > 0 && (
          <Tile size="s" onClick={() => onRemove(removable.map((l) => l.name))}>
            Remove
          </Tile>
        )}
      </Field>
    </Setting>
  )
}

// Whether changing a key needs the owner at this computer — asked the way they
// unlock it. Off where nothing can ask; turning it off asks first.
export function PresenceCheck({ presence, onChange }) {
  const { required, mechanism } = presence || {}
  const label = `Ask for ${mechanism || 'Touch ID, Windows Hello or a password'} before a key changes`
  return (
    <Setting title="Security" about="Keeps your keys safe when someone else is at this computer.">
      <Field
        label={label}
        hint={
          mechanism
            ? 'Covers changes made here and in the terminal, but not edits to the file itself.'
            : 'This computer has no way to ask.'
        }
      >
        <Toggle
          label={label}
          checked={!!required}
          disabled={!mechanism && !required}
          onChange={onChange}
        />
      </Field>
    </Setting>
  )
}
