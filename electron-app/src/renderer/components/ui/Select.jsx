import React from 'react'

// `options`: [{ value, label }], or plain strings when the two are the same.
export default function Select({ label, value, onChange, options, ...rest }) {
  return (
    <select
      className="ui-select"
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      {...rest}
    >
      {options.map((option) => {
        const { value: v, label: text } =
          typeof option === 'string' ? { value: option, label: option } : option
        return (
          <option key={v} value={v}>
            {text}
          </option>
        )
      })}
    </select>
  )
}
