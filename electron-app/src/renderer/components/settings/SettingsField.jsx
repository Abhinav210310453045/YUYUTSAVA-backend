import React from 'react'
import { Field, Select, Toggle } from '../ui'
import { isOn } from './tabs'

// One catalog setting. The name the file uses stays on the label's tooltip, for
// whoever is looking for it.
export default function SettingsField({ variable, value, onChange }) {
  const { key, label, type = 'text', help, placeholder, default: fallback, options } = variable
  const set = (next) => onChange(key, next)

  if (type === 'toggle') {
    return (
      <Field label={label} hint={help} title={key}>
        <Toggle
          label={label}
          checked={isOn(value, fallback)}
          onChange={(on) => set(on ? '1' : '0')}
        />
      </Field>
    )
  }
  if (type === 'select' && options?.length) {
    const choices = options.map((o) => ({
      value: o,
      label: o === '' ? 'Use the default' : variable.option_words?.[o] || o,
    }))
    if (!options.includes('')) choices.unshift({ value: '', label: 'Use the default' })
    return (
      <Field label={label} hint={help} title={key}>
        <Select label={label} value={value || ''} onChange={set} options={choices} />
      </Field>
    )
  }
  return (
    <Field label={label} hint={help} title={key}>
      <input
        className="ui-input"
        aria-label={label}
        type={type}
        value={value || ''}
        onChange={(e) => set(e.target.value)}
        placeholder={placeholder || fallback || ''}
        autoComplete="off"
        spellCheck={false}
      />
    </Field>
  )
}
