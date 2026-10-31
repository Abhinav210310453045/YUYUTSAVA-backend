import React, { useEffect, useRef } from 'react'
import { X } from '@phosphor-icons/react'
import { Tile } from '../ui'
import AskCard from './AskCard'

// The agent is waiting on you: the question floats just above the chat box, where
// you are already looking, and the chat stays scrollable behind it. Hiding it is
// not an answer. The agent keeps waiting and the chat box brings it back.
export default function AskPopup({ ask, position = 1, count = 1, answering, onAnswer, onHide }) {
  const ref = useRef(null)

  useEffect(() => {
    // Don't take the keyboard from someone in the middle of typing.
    const active = document.activeElement
    if (active?.value) return
    const popup = ref.current
    // A question with nothing to pick goes straight to typing.
    const form = popup?.querySelector('.ask-form')
    const typeOnly = form && !form.querySelector('.ask-form__option')
    ;(typeOnly ? form.querySelector('input') : form || popup)?.focus()
  }, [ask.ask_id])

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onHide?.(ask)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [ask, onHide])

  return (
    <div className="ask-popup" ref={ref} tabIndex={-1} role="dialog" aria-label={ask.title}>
      <AskCard
        key={ask.ask_id}
        ask={ask}
        answering={answering}
        onAnswer={onAnswer}
        count={count > 1 ? `${position} of ${count}` : ''}
        headerAction={
          <Tile
            variant="quiet"
            size="s"
            square
            aria-label="Hide for now"
            title="Hide for now. It keeps waiting."
            onClick={() => onHide?.(ask)}
          >
            <X aria-hidden />
          </Tile>
        }
      />
    </div>
  )
}
