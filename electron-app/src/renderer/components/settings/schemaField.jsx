import React, { useState } from 'react'
import { Dialog, DialogHead, Setting, Tile } from '../ui'
import SettingsField from './SettingsField'
import WakeWordsEditor from './WakeWordsEditor'

// One schema variable as a form control, or null while its depends_key hides it.
function renderField(v, settings, onChange) {
  // Conditional visibility (e.g. provider-specific keys, postgres-only fields).
  if (v.depends_key && (settings[v.depends_key] ?? '') !== v.depends_value) return null
  // Wake words get a dedicated list editor (add/remove + presets) instead of a
  // raw comma-separated text box; it hot-applies via the voice events source.
  if (v.key === 'WAKE_WORDS') {
    return (
      <WakeWordsEditor
        key={v.key}
        value={settings.WAKE_WORDS ?? v.default}
        threshold={settings.WAKE_THRESHOLD}
        onChange={onChange}
      />
    )
  }
  return <SettingsField key={v.key} variable={v} value={settings[v.key]} onChange={onChange} />
}

// Fine tuning, in a popup. It's part of the same form: the page's Save bar saves it.
function MoreSettings({ title, fields }) {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <Tile size="s" onClick={() => setOpen(true)}>
        More settings
      </Tile>
      <Dialog open={open} onClose={() => setOpen(false)} label={title} className="settings-more">
        <DialogHead title={title} onClose={() => setOpen(false)} />
        <div className="settings-more__body">{fields}</div>
      </Dialog>
    </div>
  )
}

// A tab's catalog settings. A section whose fields are all hidden doesn't show.
export function SchemaSections({ sections, settings, onChange }) {
  const fieldsOf = (vars) => vars.map((v) => renderField(v, settings, onChange)).filter(Boolean)
  return sections.map((section) => {
    const fields = fieldsOf(section.vars)
    const more = fieldsOf(section.more)
    if (!fields.length && !more.length) return null
    return (
      <Setting key={section.title} title={section.title} about={section.about}>
        {fields}
        {more.length > 0 && <MoreSettings title={section.title} fields={more} />}
      </Setting>
    )
  })
}
