import React, { useEffect, useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import { thinkingLabel, thoughtLabel } from '../../conversations/thoughts'
import Markdown from './Markdown'
import './toolBlock.css'

const elapsed = (from) => Math.max(0, Math.round((Date.now() - from) / 1000))

// One line while the model thinks and one once it has. The thinking itself is a
// click away, because it is for anyone who wants to look, and most of the time the
// answer is the point.
export default function ThinkingLine({ thought, live = false }) {
  const [open, setOpen] = useState(false)
  const [seconds, setSeconds] = useState(0)

  useEffect(() => {
    if (!live) return undefined
    const tick = () => setSeconds(elapsed(thought.startedAt ?? Date.now()))
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [live, thought.startedAt])

  const readable = !!thought.text
  return (
    <div className="thought" data-open={open}>
      <button
        type="button"
        className="thought__line"
        disabled={!readable}
        aria-expanded={readable ? open : undefined}
        onClick={() => setOpen((o) => !o)}
      >
        {live && <i aria-hidden />}
        <span>{live ? thinkingLabel(thought, seconds) : thoughtLabel(thought)}</span>
        {readable && <CaretRight aria-hidden />}
      </button>
      {open && (
        <div className="thought__text">
          <Markdown>{thought.text}</Markdown>
        </div>
      )}
    </div>
  )
}
