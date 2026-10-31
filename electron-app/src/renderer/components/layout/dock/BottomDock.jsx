import React, { useEffect, useMemo, useRef, useState } from 'react'
import { CaretUp } from '@phosphor-icons/react'
import { getLogsEnabled, setLogsEnabled } from '../../../hooks/useSSE.jsx'
import { getLogLevel, setLogLevel } from '../../../api/client'
import { startResize } from '../../../lib/resize'
import { Toggle } from '../../ui'
import TaskDetail from '../../background-tasks/TaskDetail'
import TaskRow from '../../background-tasks/TaskRow'
import { fitDock } from '../useShellLayout'
import DockLine from './DockLine'
import { useLogHistory } from './useLogHistory'

const TABS = [
  { id: 'activity', label: 'Activity' },
  { id: 'logs', label: 'Logs' },
  { id: 'tasks', label: 'Tasks' },
]
const LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
const DAEMON_LEVELS = [
  ['DEBUG', 'Everything'],
  ['INFO', 'Normal'],
  ['WARNING', 'Warnings only'],
]

function useVisibleLines(tab, events, logs, query, floor, showHttp) {
  return useMemo(() => {
    if (tab === 'activity') return events
    if (tab !== 'logs') return []
    const lowest = LEVELS.indexOf(floor)
    const q = query.trim().toLowerCase()
    return logs.filter((l) => {
      if (l.kind === 'http_log' && !showHttp) return false
      if (l.level && LEVELS.indexOf(l.level) < lowest) return false
      return !q || `${l.text} ${l.logger || ''}`.toLowerCase().includes(q)
    })
  }, [tab, events, logs, query, floor, showHttp])
}

function LogTools({ query, setQuery, floor, setFloor, showHttp, setShowHttp }) {
  const [daemonLevel, setDaemonLevel] = useState('INFO')
  const [streaming, setStreaming] = useState(getLogsEnabled)

  useEffect(() => {
    getLogLevel()
      .then((r) => setDaemonLevel(r.level))
      .catch(() => {})
  }, [])

  return (
    <div className="dock__tools">
      <input
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Filter"
        aria-label="Filter"
      />
      <select value={floor} onChange={(e) => setFloor(e.target.value)} aria-label="Show from">
        {LEVELS.map((level) => (
          <option key={level}>{level}</option>
        ))}
      </select>
      <label>
        <input
          type="checkbox"
          checked={showHttp}
          onChange={() => setShowHttp((v) => !v)}
          style={{ width: 'auto', height: 'auto', marginRight: 6 }}
        />
        Web requests
      </label>
      <span style={{ marginLeft: 'auto' }}>Detail</span>
      <select
        value={daemonLevel}
        aria-label="How much the background service logs"
        onChange={(e) => {
          setDaemonLevel(e.target.value)
          setLogLevel(e.target.value).catch(() => {})
        }}
      >
        {DAEMON_LEVELS.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <span>Live</span>
      <Toggle
        label="Show new log lines"
        checked={streaming}
        onChange={(next) => {
          setLogsEnabled(next)
          setStreaming(next)
        }}
      />
    </div>
  )
}

function Tasks({ bgTasks }) {
  const [openId, setOpenId] = useState(null)
  const tasks = useMemo(
    () =>
      Array.from(bgTasks?.values() || []).sort(
        (a, b) => (b.last_update_at || 0) - (a.last_update_at || 0),
      ),
    [bgTasks],
  )
  const open = openId ? bgTasks?.get?.(openId) || null : null
  if (tasks.length === 0) return <div className="dock__lines dock__empty">No background tasks.</div>
  return (
    <div className="dock__tasks">
      {tasks.map((t) => (
        <TaskRow key={t.task_id} task={t} onOpen={() => setOpenId(t.task_id)} />
      ))}
      {open && <TaskDetail task={open} onClose={() => setOpenId(null)} />}
    </div>
  )
}

// Like an editor's terminal panel: folded it is the status strip, and the detail
// technical people want is one click, or ⌘J, away.
export default function BottomDock({ layout, connected, events, logs, bgTasks }) {
  const { dockOpen, dockTab, dockHeight, showDockTab, toggleDock, setDockHeight } = layout
  const [query, setQuery] = useState('')
  const [floor, setFloor] = useState('INFO')
  const [showHttp, setShowHttp] = useState(false)
  const allLogs = useLogHistory(logs, dockOpen && dockTab === 'logs')
  const lines = useVisibleLines(dockTab, events, allLogs, query, floor, showHttp)
  const listRef = useRef(null)
  const followRef = useRef(true)

  useEffect(() => {
    const el = listRef.current
    if (el && followRef.current) el.scrollTop = el.scrollHeight
  }, [lines, dockOpen])

  const onScroll = (e) => {
    const el = e.currentTarget
    followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
  }
  const resize = (e) => {
    const start = fitDock(dockHeight)
    startResize(e, { axis: 'y', sizeAt: (dy) => fitDock(start - dy), onSize: setDockHeight })
  }
  const latest = events[events.length - 1]?.text

  return (
    <footer className="dock" data-open={dockOpen}>
      {dockOpen && <div className="dock__grip" onMouseDown={resize} aria-hidden />}
      <div className="dock__strip">
        <i className={`dock__dot${connected ? '' : ' dock__dot--off'}`} />
        <span className="dock__state">{connected ? 'Connected' : 'Reconnecting'}</span>
        {latest && <span className="dock__now">{latest}</span>}
        <div className="dock__tabs">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              aria-pressed={dockOpen && dockTab === tab.id}
              onClick={() => (dockOpen && dockTab === tab.id ? toggleDock() : showDockTab(tab.id))}
            >
              {tab.label}
            </button>
          ))}
          <button
            type="button"
            title="Panel (⌘J)"
            aria-label={dockOpen ? 'Hide panel' : 'Show panel'}
            onClick={toggleDock}
          >
            <span className="dock__fold">
              <CaretUp aria-hidden />
            </span>
          </button>
        </div>
      </div>
      {dockOpen && (
        <div className="dock__body" style={{ height: fitDock(dockHeight) }}>
          {dockTab === 'logs' && (
            <LogTools
              query={query}
              setQuery={setQuery}
              floor={floor}
              setFloor={setFloor}
              showHttp={showHttp}
              setShowHttp={setShowHttp}
            />
          )}
          {dockTab === 'tasks' ? (
            <Tasks bgTasks={bgTasks} />
          ) : (
            <div className="dock__lines" ref={listRef} onScroll={onScroll}>
              {lines.length === 0 && <div className="dock__empty">Nothing here yet.</div>}
              {lines.map((line, i) => (
                <DockLine key={i} line={line} />
              ))}
            </div>
          )}
        </div>
      )}
    </footer>
  )
}
