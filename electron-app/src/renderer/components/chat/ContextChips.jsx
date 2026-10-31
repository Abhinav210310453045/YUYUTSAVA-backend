import React from 'react'
import { X } from '@phosphor-icons/react'
import { Tile } from '../ui'

// What the next message will be scoped to: the board selection as removable
// pills above the composer. `chips` = [{ key, label, title? }].
export default function ContextChips({ chips, onRemoveChip, onClearChips }) {
  if (!chips || chips.length === 0) return null
  return (
    <div className="context-chips">
      <span>About</span>
      {chips.map((chip) => (
        <span key={chip.key} className="context-chip" title={chip.title || chip.label}>
          <span>{chip.label}</span>
          <button type="button" aria-label="Remove" onClick={() => onRemoveChip?.(chip.key)}>
            <X aria-hidden />
          </button>
        </span>
      ))}
      {chips.length > 1 && (
        <Tile variant="quiet" size="s" onClick={() => onClearChips?.()}>
          Clear all
        </Tile>
      )}
    </div>
  )
}
