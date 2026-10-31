import React, { useState } from 'react'
import { useTheme } from '../../hooks/useTheme'
import { contrast, readable } from '../../theme/pairs'
import { Alert, Setting } from '../ui'
import './AppearanceSettings.css'

// Choosing the two colours everything else is mixed from. The colour wells hold
// their own draft: a pair that fails is shown as failing, not applied.
export default function AppearanceSettings() {
  const { pair, presets, setPair } = useTheme()
  const [draft, setDraft] = useState(null)
  const shown = draft || pair
  const ok = readable(shown.ground, shown.ink)

  function change(part, value) {
    const next = { ground: shown.ground, ink: shown.ink, [part]: value }
    setDraft(next)
    if (setPair(next)) setDraft(null)
  }

  function choose(preset) {
    setDraft(null)
    setPair(preset)
  }

  return (
    <Setting title="Colours" about="Pick two colours. Everything else is worked out from them.">
      <div className="appearance-pairs">
        {presets.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className="appearance-pair"
            aria-pressed={!draft && pair.id === preset.id}
            onClick={() => choose(preset)}
          >
            <div
              className="appearance-pair__sample"
              style={{ background: preset.ground, color: preset.ink }}
            >
              Aa
            </div>
            <span className="appearance-pair__name">{preset.label}</span>
          </button>
        ))}
      </div>
      <div className="appearance-wells">
        <label className="appearance-well">
          <input
            type="color"
            value={shown.ground}
            onChange={(e) => change('ground', e.target.value)}
          />
          Background
        </label>
        <label className="appearance-well">
          <input type="color" value={shown.ink} onChange={(e) => change('ink', e.target.value)} />
          Text
        </label>
        <span className="appearance-ratio">{contrast(shown.ground, shown.ink).toFixed(1)}:1</span>
      </div>
      {!ok && (
        <Alert title="These two are too close.">
          Small text would be hard to read. Pick colours further apart.
        </Alert>
      )}
    </Setting>
  )
}
