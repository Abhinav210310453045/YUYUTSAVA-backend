import React, { useState } from 'react'
import { enableVoiceSource } from '../../api/client'
import { Alert, Tile } from '../ui'

// One-time wake-word setup, shown the first time the user opens the Voice panel
// before WAKE_WORDS has been chosen. Picks a wake word from the openwakeword
// pretrained models (no download config needed), seeds WAKE_WORDS in the
// daemon .env, and turns on the "voice" events source so the wake word is
// actually listened for. Dismissal (either path) persists via UI_WAKE_ONBOARDED
// so this never nags again — wake words can still be edited later in Settings.

const ONBOARDED_KEY = 'UI_WAKE_ONBOARDED'

// openwakeword ships these pretrained models — no extra download/config.
const CHOICES = [
  { value: 'hey_jarvis', label: 'Hey Jarvis', hint: 'Recommended' },
  { value: 'alexa', label: 'Alexa', hint: '' },
  { value: 'hey_mycroft', label: 'Hey Mycroft', hint: '' },
]

export default function WakeWordOnboarding({ save, onDone }) {
  const [choice, setChoice] = useState('hey_jarvis')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)

  async function enable() {
    setBusy(true)
    setError(false)
    try {
      // Seed the env (persists + picked up by CLI / full restart) and mark
      // onboarding done, then turn on the wake-word source (hot-applies).
      await save({ WAKE_WORDS: choice, [ONBOARDED_KEY]: '1' })
      await enableVoiceSource(choice)
      onDone?.(true)
    } catch {
      setError(true)
      setBusy(false)
    }
  }

  async function skip() {
    setBusy(true)
    try {
      await save({ [ONBOARDED_KEY]: '1' })
    } catch {
      /* ignore */
    }
    onDone?.(false)
  }

  return (
    <div className="wake-setup">
      <div>
        <h2>Set a wake word</h2>
        <p>
          Say it to start talking, even when YUYUTSAVA is in the background. You can change it later
          in Settings.
        </p>
        <div className="wake-setup__choices" role="radiogroup" aria-label="Wake word">
          {CHOICES.map((c) => (
            <button
              key={c.value}
              type="button"
              role="radio"
              className="wake-setup__choice"
              aria-checked={c.value === choice}
              disabled={busy}
              onClick={() => setChoice(c.value)}
            >
              {c.label}
              {c.hint && <small>{c.hint}</small>}
            </button>
          ))}
        </div>
        {error && (
          <Alert title="The wake word could not be turned on.">Try again in a moment.</Alert>
        )}
        <div className="wake-setup__acts">
          <Tile variant="quiet" size="s" disabled={busy} onClick={skip}>
            Not now
          </Tile>
          <Tile variant="primary" size="s" disabled={busy} onClick={enable}>
            {busy ? 'Turning on' : 'Use this word'}
          </Tile>
        </div>
      </div>
    </div>
  )
}
