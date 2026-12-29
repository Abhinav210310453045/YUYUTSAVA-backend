import React, { useEffect, useState } from 'react'
import { offers, progress } from '../../conversations/modelTrouble'
import ModelOptions from '../models/ModelOptions'
import { Tile } from '../ui'
import './askCard.css'

// Keeps the countdown true while there is one.
function useNow(ticking) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!ticking) return undefined
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(timer)
  }, [ticking])
  return now
}

function OtherModels({ trouble, others, onUse }) {
  return (
    <div className="trouble__others">
      <ModelOptions models={others} onPick={onUse} />
      {trouble.searching && <p className="trouble__note">Looking for more</p>}
      {!trouble.searching && !others.length && (
        <p className="trouble__note">No other model found</p>
      )}
    </div>
  )
}

// The model didn't answer. The turn is still alive behind this: the same model is being
// tried again, and whichever comes first, its answer or your choice, carries it on. So
// it asks rather than blocks: nothing here takes the keyboard.
// `onAnswer(trouble, what, modelRef)`: use, keep or stop.
export default function ModelTroubleCard({ trouble, onAnswer }) {
  const now = useNow(trouble.next_try != null)
  const [listing, setListing] = useState(false)
  useEffect(() => setListing(false), [trouble.case, trouble.title])

  const { first, others } = offers(trouble)
  const asking = trouble.state === 'asking'
  const line = progress(trouble, now)
  const use = (model) => {
    setListing(false)
    onAnswer(trouble, 'use', model.ref)
  }
  const stop = (
    <Tile variant="quiet" size="s" onClick={() => onAnswer(trouble, 'stop')}>
      Stop
    </Tile>
  )

  // Chosen: one line, and the mind can still be changed.
  if (!asking) {
    return (
      <div className="ask-popup trouble" role="status">
        <div className="ask-card trouble__line">
          <i className="ask-card__dot" aria-hidden />
          <p>{line}</p>
          <span className="ask-card__acts">
            {first && trouble.state === 'trying' && (
              <Tile size="s" onClick={() => use(first)}>
                Use {first.label}
              </Tile>
            )}
            {stop}
          </span>
        </div>
      </div>
    )
  }

  const keep = (
    <Tile
      size="s"
      variant={first ? 'tile' : 'primary'}
      disabled={!trouble.can_wait && trouble.trying}
      onClick={() => onAnswer(trouble, 'keep')}
    >
      {trouble.can_wait ? 'Keep trying' : 'Try again'}
    </Tile>
  )
  const more = (others.length > 0 || trouble.searching) && (
    <Tile size="s" aria-expanded={listing} onClick={() => setListing((on) => !on)}>
      Other models
    </Tile>
  )

  return (
    <div className="ask-popup trouble" role="alert">
      <div className="ask-card">
        <h3>{trouble.title}</h3>
        <p className="selectable trouble__text">{trouble.text}</p>
        <div className="ask-card__options">
          {first && (
            <Tile size="s" variant="primary" onClick={() => use(first)}>
              Continue with {first.label}
            </Tile>
          )}
          {trouble.can_wait ? keep : more}
          {trouble.can_wait ? more : keep}
          <span className="ask-card__acts">{stop}</span>
        </div>
        {listing && <OtherModels trouble={trouble} others={others} onUse={use} />}
        <div className="trouble__note">
          {first && (
            <p>
              {first.label}: {first.note}. For this chat only.
            </p>
          )}
          {line && <p>{line}</p>}
        </div>
      </div>
    </div>
  )
}
