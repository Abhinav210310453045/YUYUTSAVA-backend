import React from 'react'
import { Tile } from '../../ui'
import { TagChips, humanAge, phaseWords } from '../shared'

// One line per todo_events row — the frontend twin of the journey document's
// timeline humanizer (block_journey.py).
function humanizeEvent(e) {
  const p = e.payload || {}
  const title = p.title || ''
  switch (e.kind) {
    case 'card_status':
      return `Moved to ${p.to}`
    case 'objective_created':
      return `Added “${title}”`
    case 'objective_phase':
      return `“${title}” moved to ${phaseWords(p.to)}${p.reason ? `: ${p.reason}` : ''}`
    case 'objective_updated':
      return `Changed “${title}”`
    case 'objective_deleted':
      return `Removed “${title}”`
    case 'note_assigned':
      return 'Linked a note to a step'
    case 'artifact_attached':
      return `Attached ${title || 'a file'}`
    case 'journey_generated':
      return 'Wrote up the journey'
    default:
      return e.kind
  }
}

const ACTORS = { user: 'You', tinker: 'Tinker', master: 'YUYUTSAVA' }

// Under the header: tags, the card's ages, and the Activity toggle with its
// timeline.
export default function CardMeta({ card, activityOpen, onToggleActivity, events }) {
  return (
    <>
      <div className="todo-meta">
        <TagChips tags={card.tags} />
        <span>Created {humanAge(card.created_ts)}</span>
        <span>Updated {humanAge(card.updated_ts)}</span>
        <Tile variant="quiet" size="s" aria-expanded={activityOpen} onClick={onToggleActivity}>
          Activity
        </Tile>
      </div>

      {activityOpen && (
        <div className="todo-activity">
          {events.length === 0 && <span>Nothing has happened here yet.</span>}
          {events.map((e) => (
            <div key={e.event_id}>
              <span>{humanAge(e.created_ts)}</span>
              <b>{ACTORS[e.actor] || e.actor}</b>
              <span>{humanizeEvent(e)}</span>
            </div>
          ))}
        </div>
      )}
    </>
  )
}
