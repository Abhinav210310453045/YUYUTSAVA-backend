import React, { useCallback, useEffect, useState } from 'react'
import { listPinnedSessions, listSessions } from '../../api/client'
import { subscribeChats } from '../../conversations/presence'
import ChatRow from './ChatRow'

const POLL_MS = 5000
// A turn's first frame can reach us just before the daemon has named the chat.
const NAMED_MS = 700
const SHOWN = 12
// The tinker's chats belong to their TODO card, not this list.
const ORIGINS = new Set(['ui', 'cli', 'voice'])

const named = (rows) => rows.filter((s) => s.title && ORIGINS.has(s.origin))

export default function RecentChats({ activeId, liveThreads, onOpen, onDeleted, onActiveTitle }) {
  const [sessions, setSessions] = useState([])

  const load = useCallback(() => {
    Promise.all([listSessions(null, SHOWN * 2), listPinnedSessions(SHOWN)])
      .then(([recent, pinned]) => {
        const rest = named(recent).filter((s) => !s.pinned)
        setSessions([...named(pinned), ...rest].slice(0, SHOWN))
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    let named = null
    load()
    const id = setInterval(load, POLL_MS)
    const off = subscribeChats(() => {
      load()
      clearTimeout(named)
      named = setTimeout(load, NAMED_MS)
    })
    return () => {
      clearInterval(id)
      clearTimeout(named)
      off()
    }
  }, [load])

  // The frame's title follows a rename, which the chat itself never hears about.
  const activeTitle = sessions.find((s) => s.thread_id === activeId)?.title || ''
  useEffect(() => onActiveTitle?.(activeTitle), [activeTitle, onActiveTitle])

  if (sessions.length === 0) return <div className="sidebar__recent" />
  return (
    <>
      <div className="sidebar__group">Recent</div>
      <div className="sidebar__recent">
        {sessions.map((session) => (
          <ChatRow
            key={session.id}
            session={session}
            activeId={activeId}
            liveThreads={liveThreads}
            onOpen={onOpen}
            onChanged={load}
            onDeleted={onDeleted}
          />
        ))}
      </div>
    </>
  )
}
