import React from 'react'

// One labelled control inside a setting.
export default function Field({ label, hint, children }) {
  return (
    <div className="ui-field">
      <label>
        {label}
        {hint && <small>{hint}</small>}
      </label>
      {children}
    </div>
  )
}
