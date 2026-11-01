import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { listSessions } from '../../api/client'
import { useScrollRestore, useViewState } from '../../nav/useViewState'
import { Alert, PageShell, Search, Section, Segmented } from '../ui'
import { chatsShown, historyGroups, ORIGINS } from './history'
import SessionRow from './SessionRow'
import './history.css'

const POLL_MS = 5000
const LOADED = 200

function plainCount(n) {
  if (n === 0) return 'Nothing here yet.'
  return `${n} conversation${n === 1 ? '' : 's'}, by chat, voice and terminal.`
}

// Every conversation on one timeline, whichever way it happened.
export default function SessionsPanel({ onOpenSession, onChatDeleted }) {
  const [sessions, setSessions] = useState([])
  const [error, setError] = useState(null)
  const [loaded, setLoaded] = useState(false)
  const [origin, setOrigin] = useViewState('origin', 'all')
  const [query, setQuery] = useViewState('query', '')
  const scrollRef = useScrollRestore(loaded)

  const refresh = useCallback(async () => {
    try {
      setSessions(await listSessions(null, LOADED))
      setError(null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoaded(true)
    }
  }, [])

  useEffect(() => {
    refresh()
    const t = setInterval(refresh, POLL_MS)
    return () => clearInterval(t)
  }, [refresh])

  const onDeleted = useCallback(
    (session) => {
      setSessions((cur) => cur.filter((s) => s.id !== session.id))
      onChatDeleted?.(session)
    },
    [onChatDeleted],
  )

  const groups = useMemo(
    () => historyGroups(chatsShown(sessions, origin, query)),
    [sessions, origin, query],
  )
  const searching = query.trim() || origin !== 'all'

  return (
    <PageShell
      title="History"
      summary={plainCount(chatsShown(sessions).length)}
      scrollRef={scrollRef}
      actions={
        <>
          <Search value={query} onChange={setQuery} placeholder="Search your conversations" />
          <Segmented label="Show" options={ORIGINS} value={origin} onChange={setOrigin} />
        </>
      }
    >
      {error && <Alert title="Your history could not be read.">{error}</Alert>}
      {loaded && !error && groups.length === 0 && (
        <p className="ui-empty">
          {searching
            ? 'No conversations match that.'
            : 'Your conversations show up here once you start one.'}
        </p>
      )}
      {groups.map((group) => (
        <Section key={group.title} title={group.title}>
          {group.sessions.map((session) => (
            <SessionRow
              key={session.id}
              session={session}
              onDeleted={onDeleted}
              onOpenSession={onOpenSession}
            />
          ))}
        </Section>
      ))}
    </PageShell>
  )
}
