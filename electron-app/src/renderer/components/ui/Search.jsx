import React from 'react'
import { MagnifyingGlass } from '@phosphor-icons/react'

export default function Search({ value, onChange, placeholder }) {
  return (
    <label className="ui-search">
      <MagnifyingGlass aria-hidden />
      <input
        type="search"
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        spellCheck={false}
      />
    </label>
  )
}
