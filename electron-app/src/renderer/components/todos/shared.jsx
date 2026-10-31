import React from 'react'
import { PushPin } from '@phosphor-icons/react'

// Shared bits for the TODO board (TodosPanel + TodoCardView).
export { agoFrom as humanAge } from '../../lib/time'

// Think-flow phases in lane order (the exchange ObjectivePhase vocabulary):
// mainline first, off-ramps after.
export const PHASES = ['thinking', 'planning', 'doing', 'completed', 'blocked', 'abandoned']

const PHASE_WORDS = {
  thinking: 'Thinking',
  planning: 'Planning',
  doing: 'Doing',
  completed: 'Done',
  blocked: 'Blocked',
  abandoned: 'Dropped',
}

export const phaseWords = (phase) => PHASE_WORDS[phase] || phase

export function TagChips({ tags }) {
  if (!tags || tags.length === 0) return null
  return (
    <div className="todo-tags">
      {tags.map((t) => (
        <span key={t}>{t}</span>
      ))}
    </div>
  )
}

export function PinIcon() {
  return <PushPin aria-hidden weight="fill" />
}
