import React, { useEffect, useState } from 'react'
import { listSessions } from '../../api/client'
import { subscribeChats } from '../../conversations/presence'

const POLL_MS = 5000
// A turn's first frame can reach us just before the daemon has named the chat.
const NAMED_MS = 700
const SHOWN = 12
// The tinker's chats belong to their TODO card, not this list.
const ORIGINS = new Set(['ui', 'cli', 'voice'])

// What a chat is doing, most urgent first. A chat waiting on you outranks one that
// is working, and both outrank a background task it started.
function liveState(session, liveThreads) {
  if (session.needs_you) return { kind: 'asks', label: 'Waiting for your answer' }
  if (session.running) return { kind: 'working', label: 'Working' }
  if (liveThreads.has(session.thread_id)) return { kind: 'task', label: 'Background task running' }
  return null
}

export default function RecentChats({ activeId, liveThreads, onOpen }) {
  const [sessions, setSessions] = useState([])

  useEffect(() => {
    let stale = false
    let named = null
    const load = () =>
      listSessions(null, SHOWN * 2)
        .then((rows) => {
          if (stale) return
          setSessions(rows.filter((s) => s.title && ORIGINS.has(s.origin)).slice(0, SHOWN))
        })
        .catch(() => {})
    load()
    const id = setInterval(load, POLL_MS)
    const off = subscribeChats(() => {
      load()
      clearTimeout(named)
      named = setTimeout(load, NAMED_MS)
    })
    return () => {
      stale = true
      clearInterval(id)
      clearTimeout(named)
      off()
    }
  }, [])

  if (sessions.length === 0) return <div className="sidebar__recent" />
  return (
    <>
      <div className="sidebar__group">Recent</div>
      <div className="sidebar__recent">
        {sessions.map((session) => {
          const live = liveState(session, liveThreads)
          return (
            <button
              key={session.id}
              type="button"
              className="sidebar__row"
              aria-current={session.thread_id === activeId ? 'page' : null}
              onClick={() => onOpen(session)}
            >
              <span>{session.title}</span>
              {live && (
                <i
                  className={`sidebar__live sidebar__live--${live.kind}`}
                  title={live.label}
                  aria-label={live.label}
                />
              )}
            </button>
          )
        })}
      </div>
    </>
  )
}
