import React from 'react'
import { useProfile } from '../../hooks/useProfile'
import { Field, Setting } from '../ui'

export default function GeneralSettings() {
  const { name, setName } = useProfile()
  return (
    <Setting title="Your name" about="Used in greetings. It stays on this device.">
      <Field label="Name">
        <input
          className="ui-input"
          aria-label="Name"
          defaultValue={name}
          onBlur={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && e.target.blur()}
          spellCheck={false}
        />
      </Field>
    </Setting>
  )
}
