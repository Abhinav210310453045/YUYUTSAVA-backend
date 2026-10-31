import React, { useState } from 'react'
import { CaretRight, X } from '@phosphor-icons/react'
import { Select, Tile } from '../../ui'
import { PHASES, phaseWords } from '../shared'
import { NOTE_DND, OBJECTIVE_DND, hasFiles, hasType } from './common'
import NoteCard from './NoteCard'
import NoteComposer from './NoteComposer'
import { useObjectiveActions } from './useObjectiveActions'

// One objective: the header is its drag handle (phase moves), the body holds
// the reason/outcome field, its notes, and a composer. Notes and OS files
// drop onto it.

export default function ObjectiveCard({
  cardId,
  objective,
  notes,
  onCardChange,
  collapsed,
  onToggleCollapse,
  // onToggleSelect toggles THIS objective (board wraps it with the `obj:`
  // key prefix); onToggleNote toggles a nested note (board wraps `note:`).
  // Keep them separate — routing note ids through onToggleSelect would
  // double-prefix the key (`obj:note:<id>`) and break note selection.
  selectMode,
  selected,
  onToggleSelect,
  onToggleNote,
  selectedKeys,
  onDragState,
  onFilesDropped,
}) {
  const [title, setTitle] = useState(objective.title)
  const [reason, setReason] = useState(objective.reason || '')
  const [outcome, setOutcome] = useState(objective.outcome || '')
  const [over, setOver] = useState(null) // 'note' | 'file'
  const [editingTitle, setEditingTitle] = useState(false)

  const { busy, patch, onDelete, assignHere } = useObjectiveActions(cardId, objective, onCardChange)

  return (
    <div
      onDragOver={(e) => {
        if (hasFiles(e)) {
          e.preventDefault()
          e.stopPropagation()
          setOver('file')
          return
        }
        if (hasType(e, NOTE_DND)) {
          e.preventDefault()
          e.stopPropagation()
          e.dataTransfer.dropEffect = 'move'
          setOver('note')
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOver(null)
      }}
      onDrop={(e) => {
        if (hasFiles(e)) {
          e.preventDefault()
          e.stopPropagation()
          setOver(null)
          onFilesDropped?.(e.dataTransfer.files, { objectiveId: objective.objective_id })
          return
        }
        if (hasType(e, NOTE_DND)) {
          e.preventDefault()
          e.stopPropagation()
          setOver(null)
          const id = e.dataTransfer.getData(NOTE_DND)
          if (id) assignHere(id)
        }
      }}
      className="todo-step"
      data-selected={selected}
      data-over={!!over}
    >
      {/* Header = the drag handle. Cards drag phase-to-phase from here only,
          so textareas below never fight the HTML5 drag for text selection. */}
      <div
        draggable={!editingTitle}
        onDragStart={(e) => {
          e.dataTransfer.setData(OBJECTIVE_DND, objective.objective_id)
          e.dataTransfer.setData('text/plain', objective.objective_id)
          e.dataTransfer.effectAllowed = 'move'
          onDragState?.(true)
        }}
        onDragEnd={() => onDragState?.(false)}
        className="todo-step__head"
      >
        {selectMode && (
          <input
            type="checkbox"
            aria-label="Select this step"
            checked={selected}
            onChange={() => onToggleSelect?.(objective.objective_id)}
          />
        )}
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label={collapsed ? 'Show this step' : 'Hide this step'}
          onClick={() => onToggleCollapse?.(objective.objective_id)}
        >
          <CaretRight aria-hidden data-open={!collapsed} />
        </Tile>
        <input
          className="todo-step__title"
          aria-label="Step"
          data-dropped={objective.phase === 'abandoned'}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onFocus={() => setEditingTitle(true)}
          onBlur={() => {
            setEditingTitle(false)
            const t = title.trim()
            if (t && t !== objective.title) patch({ title: t })
            else setTitle(objective.title)
          }}
          onKeyDown={(e) => e.key === 'Enter' && e.target.blur()}
          disabled={busy}
          title="Click to rename"
        />
        {notes.length > 0 && <span className="todo-step__notes num">{notes.length}</span>}
        <Select
          label="Move to"
          value={objective.phase}
          onChange={(phase) => patch({ phase })}
          onMouseDown={(e) => e.stopPropagation()}
          disabled={busy}
          options={PHASES.map((p) => ({ value: p, label: phaseWords(p) }))}
        />
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label="Delete this step"
          disabled={busy}
          onClick={onDelete}
        >
          <X aria-hidden />
        </Tile>
      </div>

      {!collapsed && (
        <div className="todo-step__body">
          {(objective.phase === 'blocked' || objective.phase === 'abandoned') && (
            <textarea
              className="todo-field"
              aria-label="Why"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              onBlur={() => {
                if (reason.trim() !== (objective.reason || '')) patch({ reason: reason.trim() })
              }}
              placeholder={
                objective.phase === 'blocked' ? 'What is in the way?' : 'Why was this dropped?'
              }
              rows={2}
              disabled={busy}
            />
          )}
          {objective.phase === 'completed' && (
            <textarea
              className="todo-field"
              aria-label="Outcome"
              value={outcome}
              onChange={(e) => setOutcome(e.target.value)}
              onBlur={() => {
                if (outcome.trim() !== (objective.outcome || '')) patch({ outcome: outcome.trim() })
              }}
              placeholder="What came of this?"
              rows={2}
              disabled={busy}
            />
          )}

          {notes.length > 0 && (
            <div className="todo-step__list">
              {notes.map((n) => (
                <NoteCard
                  key={n.note_id}
                  cardId={cardId}
                  note={n}
                  onCardChange={onCardChange}
                  selectMode={selectMode}
                  selected={selectedKeys?.has(`note:${n.note_id}`) ?? false}
                  onToggleSelect={onToggleNote}
                  onDragState={onDragState}
                  onFilesDropped={onFilesDropped}
                />
              ))}
            </div>
          )}

          <NoteComposer cardId={cardId} objective={objective} onCardChange={onCardChange} compact />
        </div>
      )}
    </div>
  )
}
