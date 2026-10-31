import React, { useState } from 'react'
import { Plus } from '@phosphor-icons/react'
import { enableVoiceSource } from '../../api/client'
import { Field, Tile } from '../ui'

// openWakeWord ships these pretrained models — offer them as one-tap presets;
// custom words still work but need a matching model file.
const PRESETS = ['hey_jarvis', 'alexa', 'hey_mycroft', 'hey_rhasspy']

function parse(csv) {
  return String(csv || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

// hey_jarvis → Hey Jarvis. The stored word stays as the model names it.
function spoken(word) {
  return word
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

// List editor for WAKE_WORDS (mirrors WatchedDirsEditor). Controlled over the
// settings' comma-separated string via onChange, and additionally pushes the
// new list to the daemon's voice events-source params so it HOT-APPLIES with no
// restart (the infra added in Phase 5c). Save still persists WAKE_WORDS to .env
// so the choice survives a restart.
export default function WakeWordsEditor({ value, threshold, onChange }) {
  const words = parse(value)
  const [draft, setDraft] = useState('')

  function commit(next) {
    const csv = next.join(', ')
    onChange?.('WAKE_WORDS', csv)
    // Hot-apply now; best-effort (a stopped daemon just picks it up on next start
    // from the saved .env).
    enableVoiceSource(next, threshold || null).catch(() => {
      /* daemon down — fine */
    })
  }

  function add(word) {
    const w = (word || '').trim()
    if (!w || words.includes(w)) return
    commit([...words, w])
    setDraft('')
  }

  return (
    <>
      {words.length === 0 && <p className="settings__note">No wake words yet. Add one below.</p>}
      {words.map((w) => (
        <Field key={w} label={spoken(w)} title={w}>
          <Tile size="s" onClick={() => commit(words.filter((one) => one !== w))}>
            Remove
          </Tile>
        </Field>
      ))}
      <div className="settings__add">
        <input
          className="ui-input"
          aria-label="Add a wake word"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              add(draft)
            }
          }}
          placeholder="Your own wake word"
          spellCheck={false}
        />
        <Tile size="s" onClick={() => add(draft)}>
          <Plus aria-hidden />
          Add
        </Tile>
      </div>
      <div className="settings__acts">
        {PRESETS.filter((p) => !words.includes(p)).map((p) => (
          <Tile key={p} variant="quiet" size="s" onClick={() => add(p)}>
            <Plus aria-hidden />
            {spoken(p)}
          </Tile>
        ))}
      </div>
    </>
  )
}
