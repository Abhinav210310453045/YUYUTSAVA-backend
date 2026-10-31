import React, { useRef } from 'react'
import { CheckSquare, Lightbulb, PushPin, Scroll, X } from '@phosphor-icons/react'
import BackButton from '../../layout/BackButton'
import { Select, Tile } from '../../ui'
import ObjectiveComposer from './ObjectiveComposer'

const STATUSES = [
  { value: 'inbox', label: 'Inbox' },
  { value: 'active', label: 'Active' },
  { value: 'done', label: 'Done' },
  { value: 'archived', label: 'Archived' },
]

// The card view's top bar: back, the renamable title, progress, pin, status,
// and adding a step, Select, Journey and Tinker.
export default function CardHeader({
  cardId,
  card,
  onCardChange,
  title,
  onTitleChange,
  onTitleCommit,
  onTitleRevert,
  patching,
  patch,
  selectMode,
  onToggleSelectMode,
  journeyBusy,
  onJourney,
  thinkOpen,
  onToggleThink,
}) {
  const titleRef = useRef(null)
  const doneCount = card ? card.objectives.filter((o) => o.phase === 'completed').length : 0

  return (
    <div className="todo-head">
      <BackButton variant="labelled" label="TODOs" title="Back to TODOs" />

      {card && (
        <>
          {/* Renamable title — commit on Enter or blur, Esc reverts. */}
          <input
            ref={titleRef}
            className="todo-head__title"
            aria-label="Title"
            value={title}
            onChange={(e) => onTitleChange(e.target.value)}
            onBlur={onTitleCommit}
            onKeyDown={(e) => {
              if (e.key === 'Enter') titleRef.current?.blur()
              if (e.key === 'Escape') {
                onTitleRevert()
                titleRef.current?.blur()
              }
            }}
            disabled={patching}
            title="Click to rename"
          />

          {card.objectives.length > 0 && (
            <span className="todo-head__progress">
              {doneCount} of {card.objectives.length}
            </span>
          )}

          <Tile
            variant="quiet"
            size="s"
            square
            aria-label={card.pinned ? 'Unpin' : 'Pin to the top'}
            aria-pressed={card.pinned}
            disabled={patching}
            onClick={() => patch({ pinned: !card.pinned })}
          >
            <PushPin aria-hidden weight={card.pinned ? 'fill' : 'bold'} />
          </Tile>

          <Select
            label="Status"
            value={card.status}
            onChange={(status) => patch({ status })}
            disabled={patching}
            options={STATUSES}
          />

          <ObjectiveComposer cardId={cardId} onCardChange={onCardChange} />

          {/* Multi-select of notes and steps → a reference block seeded into the
              tinker chat. The count button appears once armed. */}
          <Tile
            size="s"
            aria-pressed={selectMode}
            title="Pick notes and steps to ask Tinker about"
            onClick={onToggleSelectMode}
          >
            {selectMode ? <X aria-hidden /> : <CheckSquare aria-hidden />}
            Select
          </Tile>

          <Tile
            size="s"
            disabled={journeyBusy}
            title="Write up this TODO's steps, notes and timeline as a document"
            onClick={onJourney}
          >
            <Scroll aria-hidden />
            {journeyBusy ? 'Writing' : 'Journey'}
          </Tile>

          <Tile
            size="s"
            aria-pressed={thinkOpen}
            title={thinkOpen ? 'Close Tinker' : 'Think this through with Tinker'}
            onClick={onToggleThink}
          >
            {thinkOpen ? <X aria-hidden /> : <Lightbulb aria-hidden />}
            Tinker
          </Tile>
        </>
      )}
    </div>
  )
}
