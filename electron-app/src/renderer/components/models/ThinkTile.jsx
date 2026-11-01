import React, { useCallback, useEffect, useState } from 'react'
import { Check } from '@phosphor-icons/react'
import { setSessionThinking } from '../../api/models'
import { useModels } from '../../hooks/useModels'
import { useSessionModels } from '../../hooks/useSessionModels'
import { Popover, Tile } from '../ui'

export const LEVELS = [
  { id: 'off', name: 'Off', about: 'Answers straight away' },
  { id: 'low', name: 'Low', about: 'A quick think' },
  { id: 'medium', name: 'Medium', about: 'Thinks before it answers' },
  { id: 'high', name: 'High', about: 'For harder problems' },
  { id: 'max', name: 'Max', about: 'As hard as this model can' },
]

// What a level comes to on this model, when that differs from its name. A budget in
// tokens says nothing to a person, so only the provider's own words are shown.
export function levelNote(thinking, id) {
  if (id === 'off' && !thinking.stops) return 'This model always thinks a little'
  const word = thinking.applied[id]
  return word && word !== id && Number.isNaN(Number(word)) ? `This model calls it ${word}` : ''
}

// How hard this chat thinks. A change applies from the next message, never in the
// middle of a turn, and reaches the helpers and background tasks the chat starts.
export default function ThinkTile({ sessionId, openSignal = 0 }) {
  const { status } = useModels()
  const [mine, publish] = useSessionModels(sessionId, status)
  const [open, setOpen] = useState(false)
  const [problem, setProblem] = useState('')
  const close = useCallback(() => setOpen(false), [])
  useEffect(() => {
    if (openSignal) setOpen(true)
  }, [openSignal])

  const thinking = mine?.thinking
  // A model with no setting has nothing to offer, and the box says nothing about it.
  if (!status?.configured || (mine && !thinking?.thinks)) return null
  const current = LEVELS.find((level) => level.id === thinking?.level)

  async function choose(id) {
    setProblem('')
    try {
      publish(await setSessionThinking(sessionId, id))
      setOpen(false)
    } catch (e) {
      setProblem(e.message)
    }
  }

  return (
    <span className="ui-anchor">
      <Tile
        size="s"
        disabled={!mine}
        title="How hard this chat thinks"
        onClick={() => setOpen((o) => !o)}
      >
        Think: {current?.name ?? 'Medium'}
      </Tile>
      <Popover open={open} onClose={close} align="right">
        <h3>How hard this chat thinks</h3>
        <div className="ui-pop__hint">
          A change applies from your next message, and to anything this chat starts.
        </div>
        {thinking &&
          LEVELS.map((level) => (
            <button
              key={level.id}
              type="button"
              className="ui-opt"
              onClick={() => choose(level.id)}
            >
              <span>
                {level.name}
                <small>{levelNote(thinking, level.id) || level.about}</small>
              </span>
              {level.id === thinking.level && (
                <em>
                  <Check aria-hidden />
                </em>
              )}
            </button>
          ))}
        {thinking && !thinking.shows_text && (
          <div className="ui-pop__hint">Its thinking can be counted, but not read.</div>
        )}
        {problem && <div className="ui-pop__hint">{problem}</div>}
      </Popover>
    </span>
  )
}
