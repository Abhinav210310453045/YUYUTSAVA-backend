import React, { useState } from 'react'
import { ClockCounterClockwise } from '@phosphor-icons/react'
import { Popover, Tile } from '../ui'
import { humanAge } from './shared'

// Clock button + list of a card's past tinker chats (newest first). Rows are named
// Claude-Code style: the chat's first user message (server-set session title) with
// a relative time + message count underneath. Selecting a row hands the session
// back to the host, which repoints the ChatPanel at it.
export default function TinkerChatHistory({ chats, activeId, onSelect, onRefresh }) {
  const [open, setOpen] = useState(false)

  const toggle = () => {
    const next = !open
    setOpen(next)
    if (next) onRefresh?.() // list can be stale (titles land after first turn)
  }

  // Zero-turn sessions are pending server discard — never worth listing,
  // except the one the pane is live on right now.
  const rows = (chats || []).filter((s) => s.message_count > 0 || s.id === activeId)

  return (
    <span className="ui-anchor">
      <Tile variant="quiet" size="s" aria-expanded={open} title="Earlier chats" onClick={toggle}>
        <ClockCounterClockwise aria-hidden />
        {rows.length > 0 && <span className="num">{rows.length}</span>}
      </Tile>
      <Popover open={open} onClose={() => setOpen(false)} side="bottom" align="end">
        <div style={{ width: 280, maxHeight: 320, overflowY: 'auto' }}>
          {rows.length === 0 && <p className="todo-hint">No earlier chats on this TODO.</p>}
          {rows.map((s) => (
            <button
              key={s.id}
              type="button"
              className="tinker-chat"
              aria-current={s.id === activeId}
              onClick={() => {
                setOpen(false)
                onSelect?.(s)
              }}
            >
              <b>{s.title || s.task_preview || 'Untitled chat'}</b>
              <small>
                {humanAge(s.updated_at)}, {s.message_count} messages
              </small>
            </button>
          ))}
        </div>
      </Popover>
    </span>
  )
}
