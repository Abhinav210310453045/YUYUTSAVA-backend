import React, { useEffect, useState } from 'react'
import { getSubagentRoster } from '../../api/client'
import { useRuntimeSettings } from '../../hooks/useRuntimeSettings'
import { Field, Setting, Toggle } from '../ui'

// The hot toggles — voice mode and the dedicated subagents. Unlike the rest of
// this panel (env vars written to the daemon .env, most of them restart-class)
// these apply immediately and are owned by the daemon, so the CLI and the voice
// overlay see the same state. There is no Save button on purpose: flipping the
// switch IS the change.

export function VoiceModeSettings() {
  const { voice, saving, setVoice } = useRuntimeSettings()
  return (
    <Setting title="Voice mode" about="The mic on the Voice page always works, whatever these say.">
      <Field
        label="Listen for the wake word"
        hint="Turning this off releases the microphone completely."
      >
        <Toggle
          label="Listen for the wake word"
          checked={voice.wake_enabled !== false}
          disabled={saving}
          onChange={(on) => setVoice({ wake_enabled: on }).catch(() => {})}
        />
      </Field>
      <Field label="Speak replies" hint="Reads answers aloud after you talk to it.">
        <Toggle
          label="Speak replies"
          checked={voice.tts_enabled !== false}
          disabled={saving}
          onChange={(on) => setVoice({ tts_enabled: on }).catch(() => {})}
        />
      </Field>
    </Setting>
  )
}

// The agents' own descriptions are written for the model that picks between them.
const HELPER_WORDS = {
  'face-watcher': 'Recognises people on your camera.',
  'file-organizer': 'Moves new downloads into your Documents folder.',
}

export function helperName(name) {
  const words = name.replace(/[-_]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function helperHint(helper) {
  if (!helper.togglable) return 'Always on.'
  return HELPER_WORDS[helper.name] || (helper.description || '').split(/(?<=\.)\s/)[0]
}

function Roster({ roster, off, saving, onToggle }) {
  return roster.map((sa) => (
    <Field key={sa.name} label={helperName(sa.name)} title={sa.name} hint={helperHint(sa)}>
      <Toggle
        label={helperName(sa.name)}
        checked={!off.has(sa.name)}
        disabled={saving || !sa.togglable}
        onChange={(on) => onToggle(sa.name, on)}
      />
    </Field>
  ))
}

export function SubagentSettings() {
  const { disabledSubagents, saving, setSubagentEnabled } = useRuntimeSettings()
  const [roster, setRoster] = useState(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    let alive = true
    getSubagentRoster()
      .then((r) => {
        if (alive) setRoster(r?.subagents || [])
      })
      .catch(() => {
        if (alive) setError(true)
      })
    return () => {
      alive = false
    }
  }, [])

  // The roster is served by the daemon from the agents it actually booted with,
  // so a subagent added later shows up here with no UI change. `disabled` from
  // the live settings wins over the snapshot the roster was fetched with.
  return (
    <Setting
      title="Helpers"
      about="Specialists your main agent can hand work to. Work already running finishes normally."
    >
      {error && <p className="settings__note">These could not be read right now.</p>}
      {!error && !roster && <p className="settings__note">Loading</p>}
      {roster?.length === 0 && <p className="settings__note">No helpers are set up.</p>}
      {roster && (
        <Roster
          roster={roster}
          off={new Set(disabledSubagents)}
          saving={saving}
          onToggle={(name, on) => setSubagentEnabled(name, on).catch(() => {})}
        />
      )}
    </Setting>
  )
}
