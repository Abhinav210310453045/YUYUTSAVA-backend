import React, { useEffect, useState, useCallback } from 'react'
import { Plus, X } from '@phosphor-icons/react'
import { listTodos, createTodo, deleteTodo } from '../../api/client'
import TodoCardView from './TodoCardView'
import { TagChips, PinIcon, humanAge } from './shared'
import { useNav } from '../../nav/NavProvider'
import { dropViewState, useScrollRestore } from '../../nav/useViewState'
import { Alert, PageShell, Tile } from '../ui'
import './TodosPanel.css'

const POLL_MS = 5000

// One board column per card status (the four exchange CardStatus values).
const COLUMNS = [
  { key: 'inbox', title: 'Inbox', empty: 'New TODOs land here.' },
  { key: 'active', title: 'Active', empty: 'Nothing in progress.' },
  { key: 'done', title: 'Done', empty: 'Nothing finished yet.' },
  { key: 'archived', title: 'Archived', empty: 'Nothing put away.' },
]

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

// What's on a card, in a line: its steps, then what's been gathered.
function cardDetail(card) {
  const parts = []
  if (card.objective_count > 0) {
    parts.push(`${card.objective_done_count} of ${plural(card.objective_count, 'step')} done`)
  }
  if (card.note_count > 0) parts.push(plural(card.note_count, 'note'))
  if (card.attachment_count > 0) parts.push(plural(card.attachment_count, 'file'))
  return parts.join(', ')
}

function TodoCard({ card, onOpen, onDeleted }) {
  const [deleting, setDeleting] = useState(false)
  const done = card.objective_count
    ? Math.round((card.objective_done_count / card.objective_count) * 100)
    : 0

  const onDelete = async () => {
    if (!confirm(`Delete "${card.title}"?\n\nIts notes and files go with it.`)) return
    setDeleting(true)
    try {
      await deleteTodo(card.card_id)
      onDeleted?.(card.card_id)
    } catch (err) {
      alert(`It could not be deleted: ${err.message}`)
      setDeleting(false)
    }
  }

  return (
    <div className="todo-card">
      <button type="button" className="todo-card__open" onClick={() => onOpen?.(card.card_id)}>
        <span className="todo-card__title">
          {card.pinned && <PinIcon />}
          {card.title}
        </span>
        <small>{cardDetail(card) || `Updated ${humanAge(card.updated_ts)}`}</small>
        <TagChips tags={card.tags} />
        {card.objective_count > 0 && (
          <div className="todo-card__track">
            <i style={{ width: `${done}%` }} />
          </div>
        )}
      </button>
      <div className="todo-card__delete">
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label={`Delete ${card.title}`}
          disabled={deleting}
          onClick={onDelete}
        >
          <X aria-hidden />
        </Tile>
      </div>
    </div>
  )
}

function Lane({ col, cards, loaded, onOpen, onDeleted }) {
  return (
    <div className="todos-lane">
      <h2>
        {col.title}
        <span className="num">{cards.length}</span>
      </h2>
      {loaded && cards.length === 0 && <p className="todos-lane__empty">{col.empty}</p>}
      {cards.map((c) => (
        <TodoCard key={c.card_id} card={c} onOpen={onOpen} onDeleted={onDeleted} />
      ))}
    </div>
  )
}

export default function TodosPanel() {
  const { params, push } = useNav()
  const [cards, setCards] = useState([])
  const [error, setError] = useState(null)
  const [loaded, setLoaded] = useState(false)
  // Which card is open is navigation state, not component state: it survives
  // leaving the tab, comes back with the back arrow, and is restored on reload.
  const openId = params.cardId || null
  const [newTitle, setNewTitle] = useState('')
  const [creating, setCreating] = useState(false)
  const scrollRef = useScrollRestore(loaded)

  const refresh = useCallback(async () => {
    try {
      setCards(await listTodos())
      setError(null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoaded(true)
    }
  }, [])

  // Poll while the board is visible — agents write TODOs too (todo_add from
  // chat/CLI), so the board tracks their changes without a manual refresh.
  useEffect(() => {
    if (openId) return undefined
    refresh()
    const t = setInterval(refresh, POLL_MS)
    return () => clearInterval(t)
  }, [refresh, openId])

  const onCreate = async () => {
    const title = newTitle.trim()
    if (!title || creating) return
    setCreating(true)
    try {
      await createTodo(title)
      setNewTitle('')
      await refresh()
    } catch (e) {
      alert(`It could not be added: ${e.message}`)
    } finally {
      setCreating(false)
    }
  }

  const onDeleted = useCallback((cardId) => {
    setCards((cur) => cur.filter((c) => c.card_id !== cardId))
    dropViewState(`todos/card/${cardId}`)
  }, [])

  const openCard = useCallback((cardId) => push({ cardId }), [push])

  if (openId) return <TodoCardView cardId={openId} />

  // Pinned cards float to the top of their column; ties keep the freshest first.
  const byStatus = {}
  for (const col of COLUMNS) byStatus[col.key] = []
  for (const c of cards) (byStatus[c.status] || byStatus.inbox).push(c)
  for (const key of Object.keys(byStatus)) {
    byStatus[key].sort((a, b) => b.pinned - a.pinned || b.updated_ts - a.updated_ts)
  }

  return (
    <PageShell
      wide
      title="TODOs"
      summary="What you and your agents are working on."
      scrollRef={scrollRef}
      actions={
        <div className="todos-new">
          <input
            className="ui-input"
            aria-label="New TODO"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && onCreate()}
            placeholder="New TODO"
          />
          <Tile disabled={creating || !newTitle.trim()} onClick={onCreate}>
            <Plus aria-hidden />
            Add
          </Tile>
        </div>
      }
    >
      {error && <Alert title="Your TODOs could not be read.">{error}</Alert>}
      <div className="todos-board">
        {COLUMNS.map((col) => (
          <Lane
            key={col.key}
            col={col}
            cards={byStatus[col.key]}
            loaded={loaded}
            onOpen={openCard}
            onDeleted={onDeleted}
          />
        ))}
      </div>
    </PageShell>
  )
}
