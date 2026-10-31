import React from 'react'
import { Tile } from '../ui'

// A standalone row for something the system needs to say — the model returned
// nothing, a history was repaired. Not a bubble: it is not something the agent
// said, and styling it as speech would misattribute it.
//
// `actions` are what the user can do about it right now ([{ id, label }], see
// conversations/noticeActions.js), offered as buttons; `onAction(id)` does
// them. The chat, the TODO card's tinker chat and the voice screen all render
// notices with this row, each mapping the actions to its own New / Retry.
const SERIOUS = new Set(['error', 'warning'])

export default function NoticeRow({ m, actions = [], onAction = null }) {
  const offered = onAction ? actions : []
  return (
    <div className="notice">
      {SERIOUS.has(m.level) && <i className="ui-hazard" aria-hidden />}
      <div>
        <p>{m.text}</p>
        {offered.length > 0 && (
          <div className="notice__acts">
            {offered.map((a) => (
              <Tile key={a.id} size="s" data-notice-action={a.id} onClick={() => onAction(a.id)}>
                {a.label}
              </Tile>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
