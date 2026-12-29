import React, { useEffect, useState } from 'react'
import { getConfigSchema } from '../../api/client'
import { Button, Labelled, Muted, TextInput } from './ui'
import { searchKeys } from './searchKeys'
import { actions, heading } from './wizardStyles'

// The setup wizard's last question, and the only one that isn't about a model.
// The fields come from the settings catalog; if it can't be read, there is
// nothing to ask and setup carries on.
export default function WebSearchStep({ busy, onBack, onNext }) {
  const [fields, setFields] = useState(null)
  const [keys, setKeys] = useState({})

  useEffect(() => {
    getConfigSchema()
      .then((schema) => setFields(searchKeys(schema)))
      .catch(() => setFields([]))
  }, [])

  const typed = Object.fromEntries(
    Object.entries(keys)
      .map(([key, value]) => [key, value.trim()])
      .filter(([, value]) => value),
  )
  const any = Object.keys(typed).length > 0
  return (
    <>
      <div style={heading}>Let YUYUTSAVA search the web?</div>
      <Muted style={{ marginBottom: 12 }}>
        It needs a key from a search service. One is enough. You can skip this and add a key later
        in Settings, under Agents &amp; tools.
      </Muted>
      {(fields || []).map((field) => (
        <Labelled key={field.key} label={field.label}>
          <TextInput
            secret
            value={keys[field.key] || ''}
            placeholder={field.placeholder}
            onChange={(value) => setKeys((cur) => ({ ...cur, [field.key]: value }))}
          />
          <Muted style={{ marginTop: 5 }}>{field.help}</Muted>
        </Labelled>
      ))}
      <div style={actions}>
        <Button onClick={onBack} disabled={busy}>
          Back
        </Button>
        {any && (
          <Button onClick={() => onNext({})} disabled={busy}>
            Skip
          </Button>
        )}
        <Button primary onClick={() => onNext(typed)} disabled={busy || !fields}>
          {finishLabel(busy, any)}
        </Button>
      </div>
    </>
  )
}

function finishLabel(busy, any) {
  if (busy) return 'Saving'
  return any ? 'Save and start' : 'Skip and start'
}
