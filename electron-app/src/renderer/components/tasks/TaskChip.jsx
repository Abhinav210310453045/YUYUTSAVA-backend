import React, { useMemo } from 'react'
import { chipLabel, isLive } from '../../hooks/backgroundTasks'
import { useSSE } from '../../hooks/useSSE.jsx'
import { Tile } from '../ui'
import './tasks.css'

// In the chat box, only once this chat has started a task.
export default function TaskChip({ threadId, onOpen }) {
  const { bgTasks } = useSSE()
  const tasks = useMemo(
    () => Array.from(bgTasks.values()).filter((t) => t.parent_thread_id === threadId),
    [bgTasks, threadId],
  )
  if (!threadId || tasks.length === 0) return null
  return (
    <Tile size="s" onClick={() => onOpen(threadId)}>
      {tasks.some(isLive) && <i className="tasks__chip-dot" aria-hidden />}
      {chipLabel(tasks)}
    </Tile>
  )
}
