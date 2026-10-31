import React, { useEffect, useState } from 'react'
import { listSessions } from '../../api/client'

const POLL_MS = 5000
const SHOWN = 12
// The tinker's chats belong to their TODO card, not this list.
const ORIGINS = new Set(['ui', 'cli', 'voice'])

export default function RecentChats({ activeId, liveThreads, onOpen }) {
  const [sessions, setSessions] = useState([])

  useEffect(() => {
    let stale = false
    const load = () =>
      listSessions(null, SHOWN * 2)
        .then((rows) => {
          if (stale) return
          const named = rows.filter((s) => s.title && s.message_count && ORIGINS.has(s.origin))
          setSessions(named.slice(0, SHOWN))
        })
        .catch(() => {})
    load()
    const id = setInterval(load, POLL_MS)
    return () => {
      stale = true
      clearInterval(id)
    }
  }, [])

  if (sessions.length === 0) return <div className="sidebar__recent" />
  return (
    <>
      <div className="sidebar__group">Recent</div>
      <div className="sidebar__recent">
        {sessions.map((session) => (
          <button
            key={session.id}
            type="button"
            className="sidebar__row"
            aria-current={session.thread_id === activeId ? 'page' : null}
            onClick={() => onOpen(session)}
          >
            <span>{session.title}</span>
            {liveThreads.has(session.thread_id) && (
              <i className="sidebar__live" aria-label="Background task running" />
            )}
          </button>
        ))}
      </div>
    </>
  )
}
