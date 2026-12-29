import React, { useCallback, useState } from 'react'
import { Tile } from '../ui'
import AskPopup from './AskPopup'

// A chat's questions: the oldest as a popup, and a chip for the ones hidden for now.
// Hiding isn't an answer. They stay pending, and the chip brings them back.
export function useWaitingAsks(asks, answerAsk) {
  const [hidden, setHidden] = useState(() => new Set())
  const hide = useCallback((ask) => setHidden((set) => new Set(set).add(ask.ask_id)), [])
  const shown = asks.filter((a) => !hidden.has(a.ask_id))

  const chip = shown.length < asks.length && (
    <Tile size="s" onClick={() => setHidden(new Set())}>
      {asks.length === 1 ? 'A question is waiting' : `${asks.length} questions waiting`}
    </Tile>
  )
  const popup = shown[0] && (
    <AskPopup
      ask={shown[0]}
      position={asks.length - shown.length + 1}
      count={asks.length}
      onAnswer={(ask, response) => answerAsk(response, ask.ask_id)}
      onHide={hide}
    />
  )
  return { popup, chip }
}
