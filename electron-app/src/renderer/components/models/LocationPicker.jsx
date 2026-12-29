import React, { useState } from 'react'
import { Select } from '../ui'
import { TextInput } from './ui'
import { OTHER, isListed, locationOptions } from './locations'

// Where a Google model runs: the usual places by name, or any region, typed.
// `field` is the setting as the daemon's catalog describes it. `unset`, when there is
// one, is the label for having no location of its own.
export default function LocationPicker({ field, value, onChange, unset = '' }) {
  const [typing, setTyping] = useState(!isListed(field, value))
  const pick = (next) => {
    setTyping(next === OTHER)
    onChange(next === OTHER ? '' : next)
  }
  return (
    <>
      <Select
        label="Location"
        value={typing ? OTHER : value}
        onChange={pick}
        options={locationOptions(field, unset)}
      />
      {typing && <TextInput value={value} onChange={onChange} placeholder={field.other_question} />}
    </>
  )
}
