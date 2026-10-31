import React, { useState } from 'react'
import { PencilSimple, X } from '@phosphor-icons/react'
import { deleteTodoNote, patchTodoNote } from '../../../api/client'
import { Tile } from '../../ui'
import { humanAge } from '../shared'
import { NOTE_DND, hasFiles } from './common'

// One note: who wrote it and when, its body and edit/delete, and the drag that
// moves it between homes.

const AUTHORS = { user: 'You', tinker: 'Tinker', master: 'YUYUTSAVA' }

export default function NoteCard({
  cardId,
  note,
  onCardChange,
  selectMode,
  selected,
  onToggleSelect,
  onDragState,
  onFilesDropped,
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(note.body)
  const [busy, setBusy] = useState(false)
  const [fileOver, setFileOver] = useState(false)

  const onSave = async () => {
    const body = draft.trim()
    if (!body || busy) return
    if (body === note.body) {
      setEditing(false)
      return
    }
    setBusy(true)
    try {
      const updated = await patchTodoNote(cardId, note.note_id, body)
      onCardChange((c) => ({
        ...c,
        notes: c.notes.map((n) => (n.note_id === updated.note_id ? updated : n)),
      }))
      setEditing(false)
    } catch (e) {
      alert(`It could not be saved: ${e.message}`)
    } finally {
      setBusy(false)
    }
  }

  const onDelete = async () => {
    if (!confirm('Delete this note?')) return
    setBusy(true)
    try {
      await deleteTodoNote(cardId, note.note_id)
      onCardChange((c) => ({ ...c, notes: c.notes.filter((n) => n.note_id !== note.note_id) }))
    } catch (e) {
      alert(`It could not be deleted: ${e.message}`)
      setBusy(false)
    }
  }

  return (
    <div
      draggable={!editing}
      onDragStart={(e) => {
        e.stopPropagation()
        e.dataTransfer.setData(NOTE_DND, note.note_id)
        e.dataTransfer.setData('text/plain', note.note_id)
        e.dataTransfer.effectAllowed = 'move'
        onDragState?.(true)
      }}
      onDragEnd={() => onDragState?.(false)}
      onDragOver={(e) => {
        if (!hasFiles(e)) return
        e.preventDefault()
        e.stopPropagation()
        setFileOver(true)
      }}
      onDragLeave={() => setFileOver(false)}
      onDrop={(e) => {
        if (!hasFiles(e)) return
        e.preventDefault()
        e.stopPropagation()
        setFileOver(false)
        onFilesDropped?.(e.dataTransfer.files, {
          noteId: note.note_id,
          objectiveId: note.objective_id || undefined,
        })
      }}
      className="todo-note"
      data-selected={selected}
      data-over={fileOver}
      style={{ cursor: editing ? 'auto' : 'grab' }}
    >
      <div className="todo-note__head">
        {selectMode && (
          <input
            type="checkbox"
            aria-label="Select this note"
            checked={selected}
            onChange={() => onToggleSelect?.(note.note_id)}
          />
        )}
        <span className="todo-note__who">
          {AUTHORS[note.author] || note.author}, {humanAge(note.updated_ts)}
        </span>
        {!editing && (
          <span className="todo-note__acts">
            <Tile
              variant="quiet"
              size="s"
              square
              aria-label="Edit note"
              disabled={busy}
              onClick={() => {
                setDraft(note.body)
                setEditing(true)
              }}
            >
              <PencilSimple aria-hidden />
            </Tile>
            <Tile
              variant="quiet"
              size="s"
              square
              aria-label="Delete note"
              disabled={busy}
              onClick={onDelete}
            >
              <X aria-hidden />
            </Tile>
          </span>
        )}
      </div>

      {editing ? (
        <>
          <textarea
            className="todo-field"
            aria-label="Note"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            autoFocus
            rows={Math.min(8, Math.max(3, draft.split('\n').length))}
          />
          <div className="todo-row">
            <Tile variant="quiet" size="s" disabled={busy} onClick={() => setEditing(false)}>
              Cancel
            </Tile>
            <Tile size="s" disabled={busy || !draft.trim()} onClick={onSave}>
              Save
            </Tile>
          </div>
        </>
      ) : (
        <div className="todo-note__body">{note.body}</div>
      )}
    </div>
  )
}
