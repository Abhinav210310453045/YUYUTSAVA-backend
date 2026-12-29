import React from 'react'
import { Check } from '@phosphor-icons/react'

// Models to pick from, each with how it has done lately. `models`: [{ ref, label, note }].
export default function ModelOptions({ models, current, onPick }) {
  return models.map((model) => (
    <button key={model.ref} type="button" className="ui-opt" onClick={() => onPick(model)}>
      <span>
        {model.label}
        {model.note && <small>{model.note}</small>}
      </span>
      {model.ref === current && (
        <em>
          <Check aria-label="In use" />
        </em>
      )}
    </button>
  ))
}
