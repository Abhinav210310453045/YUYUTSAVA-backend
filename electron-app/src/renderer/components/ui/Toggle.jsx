import React from 'react'

export default function Toggle({ label, checked, onChange, disabled }) {
  return (
    <button
      type="button"
      className="ui-toggle"
      role="switch"
      aria-label={label}
      aria-checked={!!checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    />
  )
}
