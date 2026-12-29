import React, { useEffect, useMemo, useState } from 'react'
import { listSessions } from '../../api/client'
import { TASK_GROUPS, taskGroup, taskTitle, whenLabel } from '../../hooks/backgroundTasks'
import { useSSE } from '../../hooks/useSSE.jsx'
import { Dialog, DialogHead, Segmented } from '../ui'
import TaskDetail from './TaskDetail'
import './tasks.css'

const SCOPES = [
  { value: 'here', label: 'This chat' },
  { value: 'all', label: 'All chats' },
]

// Titles for "from Tensor report". Only the chats tasks point at matter, so a
// single fetch when the popup opens covers it.
function useChatTitles(open) {
  const [titles, setTitles] = useState({})
  useEffect(() => {
    if (!open) return
    listSessions(null, 200)
      .then((rows) => setTitles(Object.fromEntries(rows.map((s) => [s.thread_id, s.title]))))
      .catch(() => {})
  }, [open])
  return titles
}

// Keeps every "2m 14s" and "5 min ago" moving while the popup is open.
function useNow(ticking) {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!ticking) return undefined
    const id = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(id)
  }, [ticking])
  return now
}

// Every background task, from either door: the top bar opens it on all chats, and
// a chat's chip opens it on that chat.
export default function TasksDialog({ request, onClose, onOpenChat, onRetry }) {
  const { bgTasks, asks } = useSSE()
  const open = !!request
  const [scope, setScope] = useState('all')
  const [picked, setPicked] = useState(null)
  const titles = useChatTitles(open)

  useEffect(() => {
    if (request) setScope(request.scope)
    else setPicked(null)
  }, [request])

  const threadId = request?.threadId || null
  const tasks = useMemo(() => {
    const all = Array.from(bgTasks.values())
    const shown = scope === 'here' ? all.filter((t) => t.parent_thread_id === threadId) : all
    return shown.sort((a, b) => (b.started_at || 0) - (a.started_at || 0))
  }, [bgTasks, scope, threadId])
  const now = useNow(open)
  const firstInGroup = TASK_GROUPS.map(([key]) =>
    tasks.find((t) => taskGroup(t.status) === key),
  ).find(Boolean)
  const task = tasks.find((t) => t.task_id === picked) || firstInGroup

  // The task on show stays on show when it finishes or stops and changes group.
  const shownId = task?.task_id
  useEffect(() => {
    if (open && shownId) setPicked(shownId)
  }, [open, shownId])

  return (
    <Dialog open={open} onClose={onClose} label="Tasks">
      <DialogHead title="Tasks" onClose={onClose}>
        {threadId && <Segmented label="Show" options={SCOPES} value={scope} onChange={setScope} />}
      </DialogHead>
      <div className="tasks__body">
        <div className="tasks__list">
          {TASK_GROUPS.map(([key, heading]) => {
            const rows = tasks.filter((t) => taskGroup(t.status) === key)
            if (rows.length === 0) return null
            return (
              <div key={key}>
                <h3>{heading}</h3>
                {rows.map((t) => (
                  <button
                    key={t.task_id}
                    type="button"
                    className="tasks__row"
                    aria-selected={t === task}
                    onClick={() => setPicked(t.task_id)}
                  >
                    <i className={`tasks__state tasks__state--${key}`} aria-hidden />
                    <span className="tasks__row-body">
                      <b>{taskTitle(t)}</b>
                      <small>
                        {scope === 'all' && titles[t.parent_thread_id] && (
                          <span>{titles[t.parent_thread_id]}</span>
                        )}
                        <time className="num">{whenLabel(t, now)}</time>
                      </small>
                    </span>
                  </button>
                ))}
              </div>
            )
          })}
        </div>
        <div className="tasks__detail">
          {task && (
            <TaskDetail
              key={task.task_id}
              task={task}
              chatTitle={titles[task.parent_thread_id]}
              ask={task.pending_ask_id ? asks.get(task.pending_ask_id) : null}
              onOpenChat={onOpenChat}
              onRetry={onRetry}
              now={now}
            />
          )}
          {!task && (
            <p className="tasks__empty">
              {scope === 'here'
                ? 'Nothing is running in this chat.'
                : 'Nothing yet. When an agent works on something in the background, it shows up here.'}
            </p>
          )}
        </div>
      </div>
    </Dialog>
  )
}
