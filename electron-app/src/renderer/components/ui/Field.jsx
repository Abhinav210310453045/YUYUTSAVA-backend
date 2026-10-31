import React from 'react'

// One labelled control inside a setting.
export default function Field({ label, hint, title, children }) {
  return (
    <div className="ui-field">
      <label title={title}>
        {label}
        {hint && <small>{hint}</small>}
      </label>
      {children}
    </div>
  )
}
