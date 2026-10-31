import React, { useState } from 'react'
import { Microphone, Stop } from '@phosphor-icons/react'
import { addTodoNote } from '../../../api/client'
import { useDictation } from '../../../hooks/useDictation'
import { Tile } from '../../ui'

// The add-a-note box, shared by General Notes and the objective cards.

export default function NoteComposer({
  cardId,
  objective = null,
  onCardChange,
  withMic = false,
  compact = false,
}) {
  const [draft, setDraft] = useState('')
  const [adding, setAdding] = useState(false)

  // STT dictation into the draft (never auto-submitted) — the mic renders
  // only in the General Notes composer, keeping one recorder per card view.
  const dictation = useDictation({
    onText: (text) =>
      setDraft((cur) => {
        if (!cur) return text
        return /\s$/.test(cur) ? cur + text : `${cur} ${text}`
      }),
    onError: (e) => alert(`Dictation did not work: ${e?.message || e}`),
  })

  const onAdd = async () => {
    const body = draft.trim()
    if (!body || adding) return
    setAdding(true)
    try {
      const note = await addTodoNote(
        cardId,
        body,
        'user',
        objective
          ? {
              objectiveId: objective.objective_id,
              phase: objective.phase,
            }
          : {},
      )
      onCardChange((c) => ({ ...c, notes: [...c.notes, note] }))
      setDraft('')
    } catch (e) {
      alert(`The note could not be added: ${e.message}`)
    } finally {
      setAdding(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <textarea
        className="todo-field"
        aria-label="New note"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        placeholder={objective ? 'Add a note to this step' : 'Add a note'}
        rows={compact ? 2 : 3}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) onAdd()
        }}
      />
      <div className="todo-row">
        {withMic && dictation.dictating && <span className="todo-hint">Listening</span>}
        {withMic && (
          <Tile
            variant="quiet"
            size="s"
            square
            aria-label={dictation.dictating ? 'Stop dictating' : 'Dictate a note'}
            disabled={dictation.finishing}
            onClick={dictation.toggle}
          >
            {dictation.dictating ? <Stop aria-hidden /> : <Microphone aria-hidden />}
          </Tile>
        )}
        <Tile size="s" disabled={adding || !draft.trim()} onClick={onAdd}>
          Add note
        </Tile>
      </div>
    </div>
  )
}
