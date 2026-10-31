import React, { useState } from 'react'
import { Plus } from '@phosphor-icons/react'
import { addTodoObjective } from '../../../api/client'
import { Tile } from '../../ui'

// The header's "add a step" field — new objectives start in thinking.
export default function ObjectiveComposer({ cardId, onCardChange }) {
  const [objComposerOpen, setObjComposerOpen] = useState(false)
  const [newObjective, setNewObjective] = useState('')
  const [addingObjective, setAddingObjective] = useState(false)

  const onAddObjective = async () => {
    const t = newObjective.trim()
    if (!t || addingObjective) return
    setAddingObjective(true)
    try {
      const obj = await addTodoObjective(cardId, t)
      onCardChange((c) => (c ? { ...c, objectives: [...c.objectives, obj] } : c))
      setNewObjective('')
      setObjComposerOpen(false)
      // New objectives land in thinking — bring that column into view.
      requestAnimationFrame(() => {
        document
          .getElementById('yy-phase-thinking')
          ?.scrollIntoView({ behavior: 'smooth', inline: 'nearest', block: 'nearest' })
      })
    } catch (e) {
      alert(`The step could not be added: ${e.message}`)
    } finally {
      setAddingObjective(false)
    }
  }

  return objComposerOpen ? (
    <input
      autoFocus
      className="ui-input"
      aria-label="New step"
      style={{ width: 220, height: 28 }}
      value={newObjective}
      onChange={(e) => setNewObjective(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onAddObjective()
        if (e.key === 'Escape') {
          setObjComposerOpen(false)
          setNewObjective('')
        }
      }}
      onBlur={() => {
        if (!newObjective.trim()) setObjComposerOpen(false)
      }}
      placeholder="New step, then Enter"
      disabled={addingObjective}
    />
  ) : (
    <Tile
      size="s"
      title="Add a small step you can check off"
      onClick={() => setObjComposerOpen(true)}
    >
      <Plus aria-hidden />
      Step
    </Tile>
  )
}
